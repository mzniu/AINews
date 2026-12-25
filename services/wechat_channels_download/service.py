"""End-to-end: share URL -> cached decrypted MP4 + signed download URL."""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from loguru import logger

from services.wechat_channels_download.decrypt import (
    KeystreamUnavailableError,
    WechatChannelsDecryptError,
    decrypt_wechat_channels_video,
)
from services.wechat_channels_download.resolver import ResolvedMedia, WechatChannelsResolveError, resolve_share_url
from services.wechat_channels_download.settings import get_cache_dir, get_cache_ttl_seconds
from services.wechat_channels_download.tokens import cache_key_for_share_url, issue_download_token, read_cache_meta, write_cache_meta
from src.utils.config import Config

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class WechatChannelsDownloadError(RuntimeError):
    code = "download_failed"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


def _safe_filename(title: str) -> str:
    base = _SAFE_NAME_RE.sub("_", (title or "video").strip())[:80].strip("._")
    return base or "video"


def _download_media(
    url: str,
    *,
    timeout: float = 300.0,
    max_bytes: int = 512 * 1024 * 1024,
    url_validator: Callable[[str], bool] | None = None,
) -> bytes:
    headers = {
        "User-Agent": Config.USER_AGENT,
        "Referer": "https://channels.weixin.qq.com/",
    }
    current_url = url
    redirects = 0
    try:
        while True:
            with requests.get(
                current_url,
                headers=headers,
                stream=True,
                timeout=timeout,
                allow_redirects=False,
            ) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("location")
                    if not location or redirects >= 5:
                        raise WechatChannelsDownloadError("媒体地址重定向次数过多或缺少目标")
                    current_url = urljoin(current_url, location)
                    redirects += 1
                    if url_validator and not url_validator(current_url):
                        raise WechatChannelsDownloadError("媒体地址重定向到非微信/腾讯 CDN")
                    continue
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
        status = getattr(getattr(exc, "response", None), "status_code", None)
        detail = f"HTTP {status}" if status else type(exc).__name__
        raise WechatChannelsDownloadError(f"下载视频失败（{detail}）") from exc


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


def _source_cache_paths(source_key: str) -> tuple[Path, Path, Path]:
    cache_dir = get_cache_dir()
    key = cache_key_for_share_url(f"ainews-source:{source_key}")
    return cache_dir, cache_dir / f"{key}.json", cache_dir / f"{key}.mp4"


def _load_cached_source(source_key: str) -> tuple[Path, dict] | None:
    _cache_dir, meta_path, video_path = _source_cache_paths(source_key)
    meta = read_cache_meta(meta_path)
    if not meta or not video_path.is_file():
        return None
    cached_at = int(meta.get("cached_at") or 0)
    if cached_at and int(time.time()) - cached_at > get_cache_ttl_seconds():
        return None
    return video_path, meta


def _safe_tencent_media_url(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return False
    trusted = ("qq.com", "qpic.cn", "weixin.qq.com")
    return bool(
        parsed.scheme == "https"
        and port in (None, 443)
        and host
        and not parsed.username
        and not parsed.password
        and any(host == suffix or host.endswith("." + suffix) for suffix in trusted)
    )


def _normalize_tencent_media_url(url: str) -> str:
    """Validate a Tencent media host and upgrade legacy HTTP links to HTTPS."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except (TypeError, ValueError):
        host = ""
        parsed = None
        port = None

    trusted_hosts = ("qq.com", "qpic.cn", "weixin.qq.com")
    trusted_host = bool(host and any(host == suffix or host.endswith("." + suffix) for suffix in trusted_hosts))
    allowed_port = port is None or (parsed.scheme == "http" and port == 80) or (parsed.scheme == "https" and port == 443)
    allowed_scheme = parsed is not None and parsed.scheme in {"http", "https"}
    safe_authority = parsed is not None and not parsed.username and not parsed.password
    if not (trusted_host and allowed_port and allowed_scheme and safe_authority):
        scheme = parsed.scheme if parsed is not None and parsed.scheme else "missing"
        safe_host = host or "missing"
        logger.warning(
            "Rejected TikHub media URL because host or scheme is not trusted (scheme={}, host={})",
            scheme,
            safe_host,
        )
        raise WechatChannelsDownloadError(
            f"TikHub 返回的媒体地址不属于受信任的微信/腾讯 CDN（协议 {scheme}，主机 {safe_host}）",
            code="media_url_rejected",
        )

    # Legacy TikHub/Channels responses may carry an HTTP CDN URL. Keep the
    # signed path/query intact while requiring TLS for the actual media fetch.
    return urlunsplit(("https", host, parsed.path, parsed.query, parsed.fragment))


def prepare_download_for_detail(detail_item: dict, *, source_key: str) -> tuple[Path, dict]:
    """Download and decrypt a fresh TikHub detail payload for a radar observation.

    Media URLs and decode keys are used only in memory because TikHub rotates both
    for each request. The durable cache stores the decrypted file and safe metadata.
    """
    cached = _load_cached_source(source_key)
    if cached:
        return cached

    from services.wechat_channels_download.resolver import _extract_media

    try:
        resolved = _extract_media({"data": detail_item})
    except WechatChannelsResolveError as exc:
        raise WechatChannelsDownloadError(str(exc), code="invalid_detail") from exc
    safe_media_url = _normalize_tencent_media_url(resolved.media_url)
    encrypted = _download_media(safe_media_url, url_validator=_safe_tencent_media_url)
    try:
        decrypted = decrypt_wechat_channels_video(encrypted, resolved.decode_key)
    except KeystreamUnavailableError:
        raise
    except WechatChannelsDecryptError as exc:
        raise WechatChannelsDownloadError(str(exc), code="decrypt_failed") from exc

    cache_dir, meta_path, video_path = _source_cache_paths(source_key)
    cache_dir.mkdir(parents=True, exist_ok=True)
    video_path.write_bytes(decrypted)
    meta = {
        "source": "channel_radar",
        "title": resolved.title,
        "file_size": len(decrypted),
        "object_id": resolved.object_id,
        "cover_url": resolved.cover_url,
        "cached_at": int(time.time()),
        "filename": f"{_safe_filename(resolved.title)}.mp4",
    }
    write_cache_meta(meta_path, meta)
    logger.info("Cached decrypted Channel Radar video: {} ({} bytes)", video_path.name, len(decrypted))
    return video_path, meta


def cached_download_link_for_source(source_key: str) -> dict | None:
    cached = _load_cached_source(source_key)
    if not cached:
        return None
    video_path, meta = cached
    token = issue_download_token(video_path.stem)
    return {
        "success": True,
        "cached": True,
        "title": meta.get("title") or "",
        "file_size": meta.get("file_size") or video_path.stat().st_size,
        "download_url": build_public_download_path(token.encode()),
        "expires_at": token.expires_at,
        "filename": meta.get("filename") or f"{video_path.stem}.mp4",
    }


def prepare_download_for_share_url(share_url: str) -> tuple[Path, dict]:
    cached = _load_cached_file(share_url)
    if cached:
        return cached

    try:
        resolved = resolve_share_url(share_url)
    except WechatChannelsResolveError as exc:
        raise WechatChannelsDownloadError(str(exc), code="invalid_detail") from exc

    encrypted = _download_media(resolved.media_url)
    try:
        decrypted = decrypt_wechat_channels_video(encrypted, resolved.decode_key)
    except KeystreamUnavailableError:
        raise
    except WechatChannelsDecryptError as exc:
        raise WechatChannelsDownloadError(str(exc), code="decrypt_failed") from exc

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
