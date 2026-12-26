"""Private, per-video analysis progress. Never expose partial results as a blueprint."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Callable

from services.viral_ref.settings import load_viral_ref_settings
from services.viral_ref.style import VISION_FIELDS


class AnalysisStopped(ValueError):
    pass


def _valid_progress(data: dict) -> bool:
    """Only replay the raw cut list and well-formed, per-segment analysis results."""
    if not isinstance(data, dict) or not isinstance(data.get("blueprint"), dict):
        return False
    blueprint = data["blueprint"]
    cuts = blueprint.get("segments")
    if not isinstance(cuts, list) or not cuts or len(cuts) != blueprint.get("segment_count"):
        return False
    duration = blueprint.get("duration_sec")
    if not math.isfinite(duration) or duration <= 0 or not math.isfinite(blueprint.get("fps") or 30):
        return False
    previous = 0
    for index, cut in enumerate(cuts):
        if (not isinstance(cut, dict) or cut.get("index") != index or "keyframe_rel" in cut
                or not previous <= cut["start_sec"] < cut["end_sec"] <= duration):
            return False
        previous = cut["end_sec"]
    frames = data.get("frames")
    if (not isinstance(frames, list) or any(type(i) is not int or not 0 <= i < len(cuts) for i in frames)
            or len(set(frames)) != len(frames)):
        return False
    chunks = data.get("chunks", [])
    if not isinstance(chunks, list):
        return False
    for item in chunks:
        if (not isinstance(item, dict) or not isinstance(item.get("text"), str)
                or not 0 <= item["start"] <= item["end"] or not math.isfinite(item["end"])):
            return False
    descriptions = data.get("vision")
    allowed = {"visual_type", "visual_intent", "content_description", "on_screen_text", *VISION_FIELDS}
    if not isinstance(descriptions, dict) or not descriptions.keys() <= {str(i) for i in frames}:
        return False
    return all(isinstance(row, dict) and row.keys() <= allowed and all(isinstance(v, str) for v in row.values())
               for row in descriptions.values())


def frame_directory(video: Path, revision: int) -> Path:
    return video.parent / (f"frames-{revision + 1}" if revision else "frames")


def discard_old_frames(video: Path, published_revision: int) -> None:
    """After publication only, retire app-generated stills without following links."""
    current = frame_directory(video, published_revision - 1)
    root = video.parent.resolve()
    for folder in root.glob("frames*"):
        if (not re.fullmatch(r"frames(?:-\d+)?", folder.name)
                or folder == current.resolve() or folder.resolve() != folder or not folder.is_dir()):
            continue
        for frame in folder.glob("seg_*.jpg"):
            if re.fullmatch(r"seg_\d+(?:\.tmp)?\.jpg", frame.name) and frame.is_file():
                frame.unlink(missing_ok=True)
        if not any(folder.iterdir()):
            folder.rmdir()


class AnalysisCheckpoint:
    def __init__(self, video: Path, revision: int, progress: Callable[[str], None], *, resume: bool):
        self.path = video.parent / "checkpoint.json"
        self.frames_dir = frame_directory(video, revision)
        self.progress = progress
        settings = load_viral_ref_settings()
        with video.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        key = [1, digest, revision, settings["analyze"], settings["understand"], settings["upload"]]
        self.data = self.read(self.path) if resume else {}
        if self.data.get("key") != key:
            self.data = {"key": key, "frames": [], "vision": {}}
            self.path.unlink(missing_ok=True)

    @staticmethod
    def read(path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if _valid_progress(data):
                return data
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            pass
        return {}

    def save(self, **updates) -> None:
        self.data.update(updates)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
