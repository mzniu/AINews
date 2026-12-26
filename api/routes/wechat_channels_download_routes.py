"""Public API: resolve WeChat Channels share URLs to downloadable links."""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse

from services.wechat_channels_download.keystream import KeystreamUnavailableError
from services.wechat_channels_download.resolver import normalize_share_url
from services.wechat_channels_download.service import (
    WechatChannelsDownloadError,
    get_cached_video_by_file_id,
    resolve_to_download_link,
)
from services.wechat_channels_download.settings import get_service_api_keys
from services.wechat_channels_download.tokens import DownloadToken

router = APIRouter(prefix="/api/wechat-channels", tags=["wechat-channels-download"])


def _extract_api_key(
    key: Optional[str],
    x_api_key: Optional[str],
    authorization: Optional[str],
) -> str:
    if key and key.strip():
        return key.strip()
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return ""


def _require_service_api_key(
    key: Optional[str] = Query(None, description="服务 API Key"),
    x_api_key: Optional[str] = Header(None, alias="X-Api-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> None:
    allowed = get_service_api_keys()
    if not allowed:
        raise HTTPException(
            status_code=503,
            detail="服务未配置 WECHAT_CHANNELS_DOWNLOAD_API_KEY(S)，无法鉴权",
        )
    provided = _extract_api_key(key, x_api_key, authorization)
    if not provided or provided not in allowed:
        raise HTTPException(status_code=401, detail="无效的 API Key")


@router.get("/resolve")
async def resolve_wechat_channels_video(
    request: Request,
    url: str = Query(..., description="视频号分享链，如 https://weixin.qq.com/sph/xxx"),
    key: Optional[str] = Query(None, description="服务 API Key（也可用 Header X-Api-Key）"),
    x_api_key: Optional[str] = Header(None, alias="X-Api-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
):
    """
    解析分享链，下载并解密视频，返回短期有效的本地下载链接。

    需要配置：
    - `WECHAT_CHANNELS_DOWNLOAD_API_KEY`：调用本接口的密钥
    - `TIKHUB_API_KEY`：上游视频号详情解析
    - `WECHAT_CHANNELS_KEYSTREAM_MODE`（默认 `auto`）：`auto` 在配置了
      `WECHAT_CHANNELS_KEYSTREAM_API_URL` 时走 sidecar，否则首次下载官方 WASM 到
      `DATA_DIR/wechat-decrypt/` 并在本机无头 Chromium 生成密钥流
    """
    _require_service_api_key(key, x_api_key, authorization)
    try:
        share_url = normalize_share_url(url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    base_url = str(request.base_url).rstrip("/")
    try:
        result = await asyncio.to_thread(resolve_to_download_link, share_url, request_base_url=base_url)
    except KeystreamUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except WechatChannelsDownloadError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return result


@router.get("/files/{token}")
async def download_wechat_channels_file(token: str, preview: bool = False):
    """通过 resolve 接口返回的 token 下载 MP4（无需 API Key，链接带签名与过期时间）。"""
    try:
        parsed = DownloadToken.decode(token)
    except ValueError as exc:
        msg = str(exc)
        status = 410 if msg == "expired" else 404
        raise HTTPException(status_code=status, detail="下载链接无效或已过期") from exc

    cached = get_cached_video_by_file_id(parsed.file_id)
    if not cached:
        raise HTTPException(status_code=404, detail="文件不存在或已被清理")

    video_path, meta = cached
    filename = str(meta.get("filename") or f"{parsed.file_id}.mp4")
    return FileResponse(
        path=video_path,
        media_type="video/mp4",
        filename=filename,
        content_disposition_type="inline" if preview else "attachment",
    )
