from __future__ import annotations

import json
import subprocess
from typing import Any

from src.utils.ffmpeg_bin import resolve_ffprobe_exe


class FfprobeError(RuntimeError):
    pass


def _ffprobe_bin() -> str:
    return resolve_ffprobe_exe()


def probe_video(path: str) -> dict[str, Any]:
    cmd = [
        _ffprobe_bin(),
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        path,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FfprobeError(f"无法运行 ffprobe: {exc}") from exc
    if proc.returncode != 0:
        if proc.returncode & 0xffffffff == 0xc0000135:
            raise FfprobeError("ffprobe 缺少运行库，请检查桌面端随附的 ffmpeg 目录或 AINEWS_FFPROBE_PATH")
        raise FfprobeError((proc.stderr or proc.stdout or "ffprobe failed").strip()[:500])
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise FfprobeError("ffprobe 输出无法解析") from exc

    duration = 0.0
    fmt = payload.get("format") or {}
    if fmt.get("duration") is not None:
        try:
            duration = float(fmt["duration"])
        except (TypeError, ValueError):
            duration = 0.0

    width = height = None
    fps = None
    for stream in payload.get("streams") or []:
        if stream.get("codec_type") != "video":
            continue
        width = stream.get("width")
        height = stream.get("height")
        rotation = next((item["rotation"] for item in stream.get("side_data_list") or [] if "rotation" in item),
                        (stream.get("tags") or {}).get("rotate"))
        try:
            if float(rotation or 0) % 180 == 90:
                width, height = height, width
        except (TypeError, ValueError):
            pass
        rate = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
        if rate and "/" in str(rate):
            num, den = str(rate).split("/", 1)
            try:
                fps = float(num) / float(den) if float(den) else None
            except (TypeError, ValueError):
                fps = None
        break

    return {
        "duration_sec": max(0.0, duration),
        "width": int(width) if width else None,
        "height": int(height) if height else None,
        "fps": round(fps, 3) if fps else None,
        "format_name": fmt.get("format_name"),
    }
