"""End-to-end: share URL -> cached decrypted MP4 + signed download URL."""
from __future__ import annotations

import os
import re
import time
import uuid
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


def _remove_cache_entry(video_path: Path, meta_path: Path) -> None:
    for path in (video_path, meta_path):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Failed to remove stale cache file {}: {}", path.name, exc)


def _load_valid_cache(video_path: Path, meta_path: Path) -> tuple[Path, dict] | None:
    """Return a cached video only when metadata, size and TTL all agree."""
    meta = read_cache_meta(meta_path)
    if not meta or not video_path.is_file():
        return None
    try:
        cached_at = int(meta.get("cached_at") or 0)
        expected_size = int(meta.get("file_size") or 0)
    except (TypeError, ValueError):
        logger.warning("Discarding cached video {} with malformed metadata", video_path.name)
        _remove_cache_entry(video_path, meta_path)
        return None
    if cached_at and int(time.time()) - cached_at > get_cache_ttl_seconds():
        return None
    try:
        actual_size = video_path.stat().st_size
    except OSError:
        return None
    if expected_size != actual_size:
        logger.warning(
            "Discarding inconsistent cached video {} (meta file_size={} actual={})",
            video_path.name,
            expected_size,
            actual_size,
        )
        _remove_cache_entry(video_path, meta_path)
        return None
    return video_path, meta


def _store_cached_video(video_path: Path, meta_path: Path, data: bytes, meta: dict) -> None:
    """Persist video then metadata atomically; never leave a half-written entry."""
    video_tmp = video_path.with_name(
        f"{video_path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        video_path.parent.mkdir(parents=True, exist_ok=True)
        with open(video_tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(video_tmp, video_path)
        write_cache_meta(meta_path, meta)
    except Exception as exc:
        try:
            video_tmp.unlink(missing_ok=True)
        except OSError:
            pass
        logger.warning(
            "Failed to persist cached video {}: {}",
            video_path.name,
            type(exc).__name__,
        )
        raise WechatChannelsDownloadError(
            "写入本地视频缓存失败，请检查磁盘空间和目录权限",
            code="cache_write_failed",
        ) from exc


def _cache_paths(share_url: str) -> tuple[Path, Path, Path]:
    cache_dir = get_cache_dir()
    key = cache_key_for_share_url(share_url)
    meta_path = cache_dir / f"{key}.json"
    return cache_dir, meta_path, cache_dir / f"{key}.mp4"


def _load_cached_file(share_url: str) -> tuple[Path, dict] | None:
    _, meta_path, video_path = _cache_paths(share_url)
    return _load_valid_cache(video_path, meta_path)


def _source_cache_paths(source_key: str) -> tuple[Path, Path, Path]:
    cache_dir = get_cache_dir()
    key = cache_key_for_share_url(f"ainews-source:{source_key}")
    return cache_dir, cache_dir / f"{key}.json", cache_dir / f"{key}.mp4"


def _load_cached_source(source_key: str) -> tuple[Path, dict] | None:
    _cache_dir, meta_path, video_path = _source_cache_paths(source_key)
    return _load_valid_cache(video_path, meta_path)


def purge_expired_cache_files(now: float | None = None) -> int:
    """Delete expired cache entries and stale .tmp files; return removed file count."""
    cache_dir = get_cache_dir()
    current = time.time() if now is None else float(now)
    ttl = get_cache_ttl_seconds()
    tmp_cutoff = current - 3600
    removed = 0
    try:
        entries = list(cache_dir.iterdir())
    except OSError as exc:
        logger.warning("Failed to scan WeChat Channels cache directory: {}", exc)
        return 0
    files = [path for path in entries if path.is_file()]

    def _expired(path: Path, meta: dict | None) -> bool:
        cached_at = 0
        if meta:
            try:
                cached_at = int(meta.get("cached_at") or 0)
            except (TypeError, ValueError):
                cached_at = 0
        if cached_at:
            return current - cached_at > ttl
        try:
            return current - path.stat().st_mtime > ttl
        except OSError:
            return False

    for path in files:
        if path.name.endswith(".tmp"):
            try:
                if path.stat().st_mtime < tmp_cutoff:
                    path.unlink()
                    removed += 1
            except OSError as exc:
                logger.warning("Failed to remove stale cache temp file {}: {}", path.name, exc)
            continue
        if path.suffix != ".mp4":
            continue
        meta_path = path.with_suffix(".json")
        meta = read_cache_meta(meta_path)
        if not _expired(path, meta):
            continue
        for target in (path, meta_path):
            try:
                if target.is_file():
                    target.unlink()
                    removed += 1
            except OSError as exc:
                logger.warning("Failed to remove expired cache file {}: {}", target.name, exc)

    for path in files:
        if path.suffix != ".json" or not path.is_file():
            continue
        if path.with_suffix(".mp4").exists():
            continue
        meta = read_cache_meta(path)
        if not _expired(path, meta):
            continue
        try:
            path.unlink()
            removed += 1
        except OSError as exc:
            logger.warning("Failed to remove orphan cache metadata {}: {}", path.name, exc)
    return removed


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

    _cache_dir, meta_path, video_path = _source_cache_paths(source_key)
    meta = {
        "source": "channel_radar",
        "title": resolved.title,
        "file_size": len(decrypted),
        "object_id": resolved.object_id,
        "cover_url": resolved.cover_url,
        "cached_at": int(time.time()),
        "filename": f"{_safe_filename(resolved.title)}.mp4",
    }
    _store_cached_video(video_path, meta_path, decrypted, meta)
    logger.info("Cached decrypted Channel Radar video: {} ({} bytes)", video_path.name, len(decrypted))
    return video_path, meta


def cached_source_video(source_key: str) -> Path | None:
    cached = _load_cached_source(source_key)
    return cached[0] if cached else None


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

    _cache_dir, meta_path, video_path = _cache_paths(share_url)
    meta = {
        "share_url": share_url,
        "title": resolved.title,
        "file_size": len(decrypted),
        "object_id": resolved.object_id,
        "cover_url": resolved.cover_url,
        "cached_at": int(time.time()),
        "filename": f"{_safe_filename(resolved.title)}.mp4",
    }
    _store_cached_video(video_path, meta_path, decrypted, meta)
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
    return _load_valid_cache(video_path, meta_path)
