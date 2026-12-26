"""Private, per-video analysis progress. Never expose partial results as a blueprint."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable

from services.viral_ref.settings import load_viral_ref_settings


class AnalysisStopped(ValueError):
    pass


class AnalysisCheckpoint:
    def __init__(self, video: Path, revision: int, progress: Callable[[str], None], *, resume: bool):
        self.path = video.parent / "checkpoint.json"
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
            if (isinstance(data, dict) and isinstance(data.get("blueprint"), dict)
                    and isinstance(data["blueprint"].get("segments"), list)
                    and isinstance(data.get("frames"), list) and isinstance(data.get("vision"), dict)):
                return data
        except (OSError, ValueError):
            pass
        return {}

    def save(self, **updates) -> None:
        self.data.update(updates)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
