"""Integrated loudness for finished videos and the audio used in them."""
from __future__ import annotations

import subprocess

from src.utils.ffmpeg_bin import resolve_ffmpeg_exe


def measure_loudness(path: str, *, duration: float | None = None) -> float:
    """Read the EBU R128 summary for the first audio stream, in LUFS."""
    command = [resolve_ffmpeg_exe(), "-hide_banner", "-nostdin", "-nostats"]
    if duration is not None and duration > 0:
        command.extend(["-t", str(duration)])
    command.extend(["-i", path, "-map", "0:a:0", "-af", "ebur128=framelog=verbose", "-f", "null", "-"])
    result = subprocess.run(
        command, capture_output=True, check=True, timeout=30, encoding="utf-8", errors="replace",
    )
    for line in reversed(result.stderr.splitlines()):
        if "I:" in line and "LUFS" in line:
            return float(line.split("I:", 1)[1].split("LUFS", 1)[0].strip())
    raise RuntimeError("没有测到响度")
