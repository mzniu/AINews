"""Download embedded article videos and extract still frames as ArticleImage assets."""
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from loguru import logger

from services.ingestion.image_intake import process_post_download_intake
from src.utils.paths import to_data_url_path

_VIDEO_URL_RE = re.compile(
    r'"(?:playUrl|video_url|mp4_url)"\s*:\s*"(https?://[^"]+\.mp4[^"]*)"',
    re.IGNORECASE,
)


def extract_video_urls_from_html(page_html: str, soup: Any | None = None) -> list[str]:
    """Best-effort embedded MP4 URLs from mobile article HTML."""
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: str | None) -> None:
        if not raw:
            return
        url = html.unescape(str(raw).strip().replace("\\/", "/"))
        if not url.startswith("http"):
            return
        if url in seen:
            return
        seen.add(url)
        found.append(url)

    if soup is not None:
        for tag in soup.find_all("meta", property="og:video"):
            add(tag.get("content"))
        for tag in soup.find_all("video"):
            add(tag.get("src"))
            add(tag.get("data-src"))

    for match in _VIDEO_URL_RE.finditer(page_html or ""):
        add(match.group(1))

    return found


def download_article_video(
    video_url: str,
    dest_dir: Path,
    *,
    index: int,
    referer: str,
    max_bytes: int = 45 * 1024 * 1024,
    timeout_sec: int = 60,
) -> dict[str, Any]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": referer or video_url,
        "Accept": "*/*",
    }
    try:
        with requests.get(video_url, headers=headers, timeout=timeout_sec, stream=True) as resp:
            resp.raise_for_status()
            ext = Path(urlparse(video_url).path).suffix.lower()
            if ext not in {".mp4", ".webm", ".mov"}:
                ctype = (resp.headers.get("content-type") or "").lower()
                ext = ".mp4" if "mp4" in ctype else ".mp4"
            dest = dest_dir / f"embedded_video_{index:02d}{ext}"
            size = 0
            with open(dest, "wb") as handle:
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    size += len(chunk)
                    if size > max_bytes:
                        handle.close()
                        dest.unlink(missing_ok=True)
                        return {"success": False, "error": "video_too_large", "original_url": video_url}
                    handle.write(chunk)
            if size < 1024:
                dest.unlink(missing_ok=True)
                return {"success": False, "error": "video_too_small", "original_url": video_url}
            rel = to_data_url_path(dest.as_posix())
            return {"success": True, "local_path": rel, "original_url": video_url, "byte_size": size}
    except Exception as exc:
        logger.warning(f"embedded video download failed: {video_url[:80]}… — {exc}")
        return {"success": False, "error": str(exc), "original_url": video_url}


def extract_video_frame_paths(
    video_path: Path,
    frames_dir: Path,
    *,
    max_frames: int = 3,
    prefix: str,
    reserved_paths: set[Path] | None = None,
) -> list[Path]:
    from services.video_embedding_service import VideoEmbeddingService

    import cv2

    frames_dir.mkdir(parents=True, exist_ok=True)
    arrays = VideoEmbeddingService.extract_video_frames(
        str(video_path),
        max_frames=max(1, min(int(max_frames), 6)),
    )
    reserved = set()
    for item in reserved_paths or []:
        try:
            reserved.add(Path(item).resolve())
        except OSError:
            continue
    paths: list[Path] = []
    for idx, frame in enumerate(arrays, start=1):
        out = frames_dir / f"{prefix}_frame_{idx:02d}.jpg"
        n = 1
        while n <= 50:
            try:
                resolved = out.resolve()
            except OSError:
                resolved = out
            if resolved not in reserved:
                break
            out = frames_dir / f"{prefix}_frame_{idx:02d}_{n}.jpg"
            n += 1
        if cv2.imwrite(str(out), frame):
            paths.append(out)
    return paths


def intake_embedded_videos(
    video_urls: list[str],
    *,
    images_dir: Path,
    referer: str,
    start_sort_order: int,
    max_videos: int = 1,
    max_frames_per_video: int = 3,
    session=None,
    article_id: str | None = None,
    batch: list | None = None,
    reserved_paths: set[Path] | None = None,
    near_index=None,
    on_progress=None,
    exact_only: bool = False,
) -> list[dict[str, Any]]:
    """Download videos and register extracted frames as image assets."""
    records: list[dict[str, Any]] = []
    videos_dir = images_dir.parent / "videos"
    sort_order = start_sort_order
    for vidx, video_url in enumerate(video_urls[: max(0, int(max_videos))], start=1):
        dl = download_article_video(video_url, videos_dir, index=vidx, referer=referer)
        if not dl.get("success"):
            continue
        local = dl.get("local_path")
        if not local:
            continue
        from src.utils.paths import resolve_local_asset_path

        video_file = resolve_local_asset_path(local)
        if video_file is None or not video_file.is_file():
            continue
        frame_paths = extract_video_frame_paths(
            video_file,
            images_dir,
            max_frames=max_frames_per_video,
            prefix=f"v{vidx}",
            reserved_paths=reserved_paths,
        )
        for fpath in frame_paths:
            if on_progress is not None:
                on_progress(f"抽取视频帧 {fpath.name}")
            sort_order += 1
            rel = to_data_url_path(fpath.as_posix())
            record = {
                "original_url": f"{video_url}#frame={fpath.name}",
                "sort_order": sort_order,
                "origin": "embedded_video_frame",
                "download_status": "ok",
                "local_path": rel,
            }
            if session is not None and article_id is not None:
                from services.ingestion.image_content_dedupe import (
                    candidate_from_record,
                    settle_downloaded_image,
                )

                fields = settle_downloaded_image(
                    session,
                    article_id=article_id,
                    original_url=record["original_url"],
                    local_path=rel,
                    sha256=None,
                    download_status="ok",
                    batch=batch or [],
                    near_index=near_index,
                    exact_only=exact_only,
                )
                if fields is None:
                    continue
                record.update(fields)
                kept = candidate_from_record(article_id, record)
                if kept is not None and batch is not None:
                    batch.append(kept)
            else:
                record.update(
                    process_post_download_intake(
                        original_url=record["original_url"],
                        download_status="ok",
                        local_path=rel,
                    )
                )
            records.append(record)
    return records
