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
    explicit_ffmpeg = (os.environ.get("AINEWS_FFMPEG_PATH") or "").strip()
    if ffmpeg_exe and explicit_ffmpeg:
        out.append(Path(ffmpeg_exe).with_name(names[0]))
    resource = get_resource_dir()
    for root in (resource, resource.parent):
        out.extend((root / "ffmpeg") / n for n in names)
    # Windows PATH sometimes contains just the small compositor executable
    # copied out of node_modules, without the DLLs needed to launch it.
    if names[0] == "ffprobe.exe":
        for root in (resource, resource / "app"):
            compositor = root / "remotion/node_modules/@remotion/compositor-win32-x64-msvc"
            if any(compositor.glob("avcodec-*.dll")):
                out.append(compositor / names[0])
    if ffmpeg_exe and not explicit_ffmpeg:
        out.append(Path(ffmpeg_exe).with_name(names[0]))
    return out


def find_ffmpeg_exe() -> str | None:
    for cand in _ffmpeg_candidates():
        found = _as_file(cand)
        if found is not None:
            return str(found)
    return shutil.which("ffmpeg")


def configure_ffmpeg_env(env: dict[str, str]) -> str | None:
    """Make the resolved FFmpeg available by name to a child process."""
    ffmpeg = find_ffmpeg_exe()
    if ffmpeg is None:
        return None
    ffmpeg_dir = str(Path(ffmpeg).resolve().parent)
    existing_parts = [part for part in env.get("PATH", "").split(os.pathsep) if part]
    normalized_parts = {os.path.normcase(part) for part in existing_parts}
    if os.path.normcase(ffmpeg_dir) not in normalized_parts:
        env["PATH"] = os.pathsep.join([ffmpeg_dir, *existing_parts])
    return ffmpeg


def resolve_ffmpeg_exe() -> str:
    return find_ffmpeg_exe() or "ffmpeg"


def resolve_ffprobe_exe() -> str:
    return find_ffprobe_exe() or "ffprobe"


def find_ffprobe_exe() -> str | None:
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
    return shutil.which("ffprobe")
