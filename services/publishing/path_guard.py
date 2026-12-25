"""Path whitelist helpers for publishing."""
from __future__ import annotations

from pathlib import Path

from src.utils.config import Config
from src.utils.paths import get_data_dir, resolve_data_path


class PathGuardError(ValueError):
    pass


def _root() -> Path:
    return Config.ROOT_DIR.resolve()


def _allowed_video_roots() -> list[Path]:
    data = get_data_dir().resolve()
    return [
        (data / "videos").resolve(),
        (data / "local_uploads").resolve(),
        (data / "premium-videos").resolve(),
    ]


def _video_path_allowed(candidate: Path) -> bool:
    for allowed in _allowed_video_roots():
        allowed.mkdir(parents=True, exist_ok=True)
        if allowed in candidate.parents or candidate == allowed:
            return True
    return False


def resolve_video_path(raw: str) -> Path:
    cleaned = (raw or "").strip().lstrip("/").replace("\\", "/")
    if not cleaned:
        raise PathGuardError("video_path 不能为空")
    candidate = resolve_data_path(cleaned).resolve()
    if not _video_path_allowed(candidate):
        raise PathGuardError(f"video_path 不在允许目录: {raw}")
    if candidate.suffix.lower() != ".mp4":
        raise PathGuardError("video_path 必须是 .mp4")
    if not candidate.is_file():
        raise PathGuardError(f"视频文件不存在: {candidate}")
    return candidate


def resolve_cover_path(raw: str | None) -> Path | None:
    if not raw:
        return None
    cleaned = raw.strip().lstrip("/").replace("\\", "/")
    candidate = resolve_data_path(cleaned).resolve()
    allowed = (get_data_dir() / "publish" / "covers").resolve()
    allowed.mkdir(parents=True, exist_ok=True)
    if allowed not in candidate.parents and candidate != allowed:
        raise PathGuardError(f"cover_path 不在允许目录: {raw}")
    if not candidate.is_file():
        raise PathGuardError(f"封面文件不存在: {candidate}")
    return candidate


def cover_display_revision(raw: str | None) -> str | None:
    """Stable token that changes when the cover file bytes are rewritten."""
    try:
        path = resolve_cover_path(raw)
    except PathGuardError:
        return None
    if path is None:
        return None
    return str(path.stat().st_mtime_ns)


def to_relative_posix(path: Path) -> str:
    resolved = path.resolve()
    data_root = get_data_dir().resolve()
    rel = resolved.relative_to(data_root).as_posix()
    return f"data/{rel}"
