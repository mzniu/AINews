"""Resolve bundled or PATH ffmpeg/ffprobe (desktop sets AINEWS_FFMPEG_PATH)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from src.utils.paths import get_resource_dir


def _exe_name(base: str) -> str:
    return f"{base}.exe" if os.name == "nt" else base


def _as_file(path: Path) -> Path | None:
    if path.is_file():
        return path
    return None


def _ffmpeg_candidates() -> list[Path]:
    names = [_exe_name("ffmpeg")]
    env = (os.environ.get("AINEWS_FFMPEG_PATH") or "").strip()
    out: list[Path] = []
    if env:
        p = Path(env)
        out.append(p)
        if p.is_dir():
            out.extend(p / n for n in names)
        else:
            out.extend(p.parent / n for n in names)
    resource = get_resource_dir()
    for root in (resource, resource.parent):
        folder = root / "ffmpeg"
        out.extend(folder / n for n in names)
    return out


def _ffprobe_candidates(ffmpeg_exe: str | None) -> list[Path]:
    names = [_exe_name("ffprobe")]
    env = (os.environ.get("AINEWS_FFPROBE_PATH") or "").strip()
    out: list[Path] = []
    if env:
        p = Path(env)
        out.append(p)
        if p.is_dir():
            out.extend(p / n for n in names)
    if ffmpeg_exe:
        out.append(Path(ffmpeg_exe).with_name(names[0]))
    resource = get_resource_dir()
    for root in (resource, resource.parent):
        out.extend((root / "ffmpeg") / n for n in names)
    return out


def resolve_ffmpeg_exe() -> str:
    for cand in _ffmpeg_candidates():
        found = _as_file(cand)
        if found is not None:
            return str(found)
    return shutil.which("ffmpeg") or "ffmpeg"


def resolve_ffprobe_exe() -> str:
    ffmpeg = None
    env_ff = (os.environ.get("AINEWS_FFMPEG_PATH") or "").strip()
    if env_ff:
        p = Path(env_ff)
        if p.is_file():
            ffmpeg = str(p)
        elif (p / _exe_name("ffmpeg")).is_file():
            ffmpeg = str(p / _exe_name("ffmpeg"))
    if ffmpeg is None:
        try:
            resolved = resolve_ffmpeg_exe()
            if Path(resolved).is_file():
                ffmpeg = resolved
        except OSError:
            ffmpeg = None
    for cand in _ffprobe_candidates(ffmpeg):
        found = _as_file(cand)
        if found is not None:
            return str(found)
    return shutil.which("ffprobe") or "ffprobe"
