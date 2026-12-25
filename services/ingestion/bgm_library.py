"""Persistent BGM library metadata and user uploads."""
from __future__ import annotations

import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.utils.paths import get_data_dir, get_resource_dir


MAX_UPLOAD_BYTES = 50 * 1024 * 1024
ALLOWED_SUFFIXES = {".mp3"}
TOPICS = {
    "release": "新品与突破",
    "research": "技术与实测",
    "market": "商业与市场",
    "risk": "风险与监管",
    "people": "人物与教程",
    "general": "综合资讯",
}
METADATA_PATH = "config/bgm_library.json"


def _metadata_file() -> Path:
    path = get_data_dir() / METADATA_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def load_metadata() -> dict[str, dict[str, Any]]:
    path = _metadata_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {str(key): value for key, value in raw.items() if isinstance(value, dict)}


def save_metadata(data: dict[str, dict[str, Any]]) -> None:
    path = _metadata_file()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def metadata_for(filename: str) -> dict[str, Any]:
    return load_metadata().get(Path(filename).name, {})


def _safe_name(value: str, fallback: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "").strip())
    return text[:80] or fallback


def _is_mp3_audio(content: bytes) -> bool:
    if not content:
        return False
    if content[:3] == b"ID3":
        return True
    limit = min(len(content) - 1, 4096)
    return any(content[index] == 0xFF and content[index + 1] & 0xE0 == 0xE0 for index in range(max(0, limit)))


def _topic(value: str | None) -> str:
    candidate = str(value or "general").strip().lower()
    return candidate if candidate in TOPICS else "general"


def _file_path(path: str | Path) -> Path:
    raw = str(path).replace("\\", "/").lstrip("/")
    if raw.startswith("data/music/"):
        return get_data_dir() / Path(raw).relative_to("data")
    if raw.startswith("static/music/"):
        return get_resource_dir() / raw
    return Path(path)


def _builtin_metadata(filename: str) -> tuple[str, str, str]:
    from services.ingestion.bgm_picker import SCORES, TRACKS, track_name

    topic = TRACKS.get(filename, ("general", ""))[0]
    return track_name(filename), topic, "builtin"


def _builtin_auto_enabled(filename: str) -> bool:
    from services.ingestion.bgm_picker import (
        LEGACY_TOPIC_TRACKS,
        SCORES,
        TRACKS,
        is_piano_track,
    )

    lowered = filename.lower()
    legacy_tracks = {
        track
        for topic_tracks in LEGACY_TOPIC_TRACKS.values()
        for track in topic_tracks
    }
    return (
        filename in TRACKS
        or filename in legacy_tracks
        or is_piano_track(filename)
        or any(lowered.startswith(f"{topic}-") for topic in SCORES)
    )


def list_tracks() -> list[dict[str, Any]]:
    metadata = load_metadata()
    roots = [
        (get_resource_dir() / "static" / "music", "static/music", "builtin"),
        (get_data_dir() / "music", "data/music", "user"),
    ]
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root, prefix, source in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.mp3"), key=lambda item: item.name.lower()):
            if not path.is_file() or not path.stat().st_size:
                continue
            stored_path = f"{prefix}/{path.name}"
            if stored_path in seen:
                continue
            seen.add(stored_path)
            custom = metadata.get(path.name, {}) if source == "user" else {}
            if source == "builtin":
                name, topic, source_label = _builtin_metadata(path.name)
            else:
                name = _safe_name(custom.get("name"), path.stem)
                topic = _topic(custom.get("topic"))
                source_label = "user"
            enabled = bool(custom.get("enabled", True)) if source == "user" else _builtin_auto_enabled(path.name)
            items.append(
                {
                    "id": stored_path,
                    "path": stored_path,
                    "url": f"/{stored_path}",
                    "filename": path.name,
                    "name": name,
                    "topic": topic,
                    "topic_label": TOPICS.get(topic, TOPICS["general"]),
                    "source": source_label,
                    "enabled": enabled,
                    "size": path.stat().st_size,
                    "created_at": custom.get("created_at") if source == "user" else None,
                }
            )
    return items


def save_upload(filename: str, content: bytes, *, name: str = "", topic: str = "general", enabled: bool = True) -> dict[str, Any]:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError("目前仅支持 MP3 文件")
    if not content:
        raise ValueError("音频文件不能为空")
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("音频文件不能超过 50MB")
    if not _is_mp3_audio(content):
        raise ValueError("文件内容不是有效的 MP3 音频")

    music_dir = get_data_dir() / "music"
    music_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"user-{uuid.uuid4().hex}.mp3"
    target = music_dir / stored_name
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(content)
    os.replace(temporary, target)

    metadata = load_metadata()
    metadata[stored_name] = {
        "name": _safe_name(name, Path(filename).stem),
        "topic": _topic(topic),
        "enabled": bool(enabled),
        "original_filename": Path(filename).name[:180],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    save_metadata(metadata)
    item = next(row for row in list_tracks() if row["filename"] == stored_name)
    return item


def resolve_track_path(stored_path: str) -> Path | None:
    path = _file_path(stored_path)
    return path if path.is_file() else None
