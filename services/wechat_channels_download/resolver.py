"""Resolve WeChat Channels share URLs via TikHub."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import requests

from services.wechat_channels_download.settings import get_tikhub_api_key, get_tikhub_base_url

SHARE_URL_RE = re.compile(r"^https://weixin\.qq\.com/sph/[A-Za-z0-9]+/?(?:\?.*)?$")


class WechatChannelsResolveError(RuntimeError):
    pass


@dataclass(frozen=True)
class ResolvedMedia:
    title: str
    media_url: str
    decode_key: str
    file_size: int | None
    cover_url: str | None
    object_id: str | None


def normalize_share_url(url: str) -> str:
    text = (url or "").strip()
    if not text:
        raise WechatChannelsResolveError("缺少 url 参数")
    if not SHARE_URL_RE.match(text):
        raise WechatChannelsResolveError("url 必须是微信视频号分享链：https://weixin.qq.com/sph/…")
    return text.rstrip("/")


def _pick_str(*values: Any) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


def _pick_int(*values: Any) -> int | None:
    for value in values:
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _build_full_media_url(media: dict[str, Any]) -> str:
    full_url = _pick_str(media.get("full_url"))
    if full_url:
        return full_url

    base = _pick_str(media.get("url"))
    token = _pick_str(media.get("url_token"))
    if base and token:
        if token.startswith("&") or token.startswith("?"):
            return f"{base}{token}"
        return f"{base}&{token.lstrip('&')}"
    if base:
        return base
    return ""


def _extract_media(payload: dict[str, Any]) -> ResolvedMedia:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload

    media_obj = data.get("media") if isinstance(data.get("media"), dict) else None
    if media_obj:
        media = media_obj
        title = _pick_str(
            data.get("title"),
            data.get("description"),
            (data.get("object_desc") or {}).get("description") if isinstance(data.get("object_desc"), dict) else "",
        )
    else:
        object_desc = data.get("object_desc") if isinstance(data.get("object_desc"), dict) else {}
        media_list = object_desc.get("media") if isinstance(object_desc.get("media"), list) else []
        media = media_list[0] if media_list and isinstance(media_list[0], dict) else {}
        title = _pick_str(object_desc.get("description"), data.get("title"))

    if not isinstance(media, dict) or not media:
        raise WechatChannelsResolveError("解析结果中未找到 media 信息")

    media_url = _build_full_media_url(media)
    decode_key = _pick_str(media.get("decode_key"), media.get("decodeKey"))
    if not media_url:
        raise WechatChannelsResolveError("解析结果缺少可下载的视频地址")
    if not decode_key:
        raise WechatChannelsResolveError("解析结果缺少 decode_key，无法解密视频")

    cover_url = _pick_str(
        media.get("cover_url"),
        media.get("coverUrl"),
        media.get("cover_img_url"),
        media.get("coverImgUrl"),
        media.get("thumb_url"),
        media.get("full_cover_url"),
        media.get("fullCoverUrl"),
        data.get("cover_url"),
        data.get("cover_img_url"),
        data.get("thumb_url"),
        (data.get("object_desc") or {}).get("cover_url") if isinstance(data.get("object_desc"), dict) else "",
        (data.get("object_desc") or {}).get("cover_img_url") if isinstance(data.get("object_desc"), dict) else "",
        (data.get("object_desc") or {}).get("thumb_url") if isinstance(data.get("object_desc"), dict) else "",
    ) or None
    object_id = _pick_str(data.get("id"), data.get("object_id"), payload.get("object_id")) or None

    return ResolvedMedia(
        title=title or "wechat_channels_video",
        media_url=media_url,
        decode_key=decode_key,
        file_size=_pick_int(media.get("file_size"), media.get("full_file_size")),
        cover_url=cover_url,
        object_id=object_id,
    )


def resolve_share_url(share_url: str, *, timeout: float = 60.0) -> ResolvedMedia:
    share_url = normalize_share_url(share_url)
    api_key = get_tikhub_api_key()
    if not api_key:
        raise WechatChannelsResolveError("未配置 TIKHUB_API_KEY，无法解析视频号分享链")

    endpoint = f"{get_tikhub_base_url()}/api/v1/wechat_channels/v2/fetch_video_detail"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    body = {"share_url": share_url, "raw": False}

    try:
        resp = requests.post(endpoint, headers=headers, json=body, timeout=timeout)
    except requests.RequestException as exc:
        raise WechatChannelsResolveError(f"上游解析请求失败: {exc}") from exc

    if resp.status_code >= 400:
        raise WechatChannelsResolveError(f"上游解析失败 HTTP {resp.status_code}: {resp.text[:300]}")

    try:
        payload = resp.json()
    except ValueError as exc:
        raise WechatChannelsResolveError("上游返回非 JSON 响应") from exc

    code = payload.get("code")
    if code not in (None, 0, 200):
        message = _pick_str(payload.get("message_zh"), payload.get("message"), payload.get("detail"))
        raise WechatChannelsResolveError(message or f"上游解析失败 code={code}")

    return _extract_media(payload)
