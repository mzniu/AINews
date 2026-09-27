"""End-to-end: share URL -> cached decrypted MP4 + signed download URL."""
from __future__ import annotations

import re
import time
from pathlib import Path

import requests
from loguru import logger

from services.wechat_channels_download.decrypt import WechatChannelsDecryptError, decrypt_wechat_channels_video
from services.wechat_channels_download.resolver import ResolvedMedia, WechatChannelsResolveError, resolve_share_url
from services.wechat_channels_download.settings import get_cache_dir, get_cache_ttl_seconds
from services.wechat_channels_download.tokens import cache_key_for_share_url, issue_download_token, read_cache_meta, write_cache_meta
from src.utils.config import Config

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class WechatChannelsDownloadError(RuntimeError):
    pass


def _safe_filename(title: str) -> str:
    base = _SAFE_NAME_RE.sub("_", (title or "video").strip())[:80].strip("._")
    return base or "video"


def _download_media(url: str, *, timeout: float = 300.0, max_bytes: int = 512 * 1024 * 1024) -> bytes:
    headers = {
        "User-Agent": Config.USER_AGENT,
        "Referer": "https://channels.weixin.qq.com/",
    }
    try:
        with requests.get(url, headers=headers, stream=True, timeout=timeout) as resp:
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise WechatChannelsDownloadError("视频体积超过允许上限")
                chunks.append(chunk)
            return b"".join(chunks)
    except requests.RequestException as exc:
        raise WechatChannelsDownloadError(f"下载视频失败: {exc}") from exc


def _cache_paths(share_url: str) -> tuple[Path, Path, Path]:
    cache_dir = get_cache_dir()
    key = cache_key_for_share_url(share_url)
    meta_path = cache_dir / f"{key}.json"
    return cache_dir, meta_path, cache_dir / f"{key}.mp4"


def _load_cached_file(share_url: str) -> tuple[Path, dict] | None:
    _, meta_path, video_path = _cache_paths(share_url)
    meta = read_cache_meta(meta_path)
    if not meta or not video_path.is_file():
        return None
    cached_at = int(meta.get("cached_at") or 0)
    if cached_at and int(time.time()) - cached_at > get_cache_ttl_seconds():
        return None
    return video_path, meta


def prepare_download_for_share_url(share_url: str) -> tuple[Path, dict]:
    cached = _load_cached_file(share_url)
    if cached:
        return cached

    try:
        resolved = resolve_share_url(share_url)
    except WechatChannelsResolveError as exc:
        raise WechatChannelsDownloadError(str(exc)) from exc

    encrypted = _download_media(resolved.media_url)
    try:
        decrypted = decrypt_wechat_channels_video(encrypted, resolved.decode_key)
    except WechatChannelsDecryptError as exc:
        raise WechatChannelsDownloadError(str(exc)) from exc

    cache_dir, meta_path, video_path = _cache_paths(share_url)
    cache_dir.mkdir(parents=True, exist_ok=True)
    video_path.write_bytes(decrypted)

    meta = {
        "share_url": share_url,
        "title": resolved.title,
        "file_size": len(decrypted),
        "object_id": resolved.object_id,
        "cover_url": resolved.cover_url,
        "cached_at": int(time.time()),
        "filename": f"{_safe_filename(resolved.title)}.mp4",
    }
    write_cache_meta(meta_path, meta)
    logger.info("Cached WeChat Channels video: {} ({} bytes)", video_path.name, len(decrypted))
    return video_path, meta


def build_public_download_path(token: str) -> str:
    return f"/api/wechat-channels/files/{token}"


def resolve_to_download_link(share_url: str, *, request_base_url: str) -> dict:
    video_path, meta = prepare_download_for_share_url(share_url)
    file_id = video_path.stem
    token = issue_download_token(file_id)
    download_path = build_public_download_path(token.encode())
    base = request_base_url.rstrip("/")
    return {
        "success": True,
        "title": meta.get("title") or "",
        "file_size": meta.get("file_size") or video_path.stat().st_size,
        "object_id": meta.get("object_id"),
        "cover_url": meta.get("cover_url"),
        "download_url": f"{base}{download_path}",
        "expires_at": token.expires_at,
        "filename": meta.get("filename") or f"{file_id}.mp4",
    }


def get_cached_video_by_file_id(file_id: str) -> tuple[Path, dict] | None:
    if not re.fullmatch(r"[a-f0-9]{24}", file_id or ""):
        return None
    cache_dir = get_cache_dir()
    video_path = cache_dir / f"{file_id}.mp4"
    meta_path = cache_dir / f"{file_id}.json"
    meta = read_cache_meta(meta_path)
    if not video_path.is_file() or not meta:
        return None
    return video_path, meta
