"""Frame-difference cut detection (Huashu breakdown / dsh-video-watching style)."""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from typing import Any

import numpy as np

from services.viral_ref.settings import load_viral_ref_settings
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe


def _analyze_cfg() -> dict[str, Any]:
    return load_viral_ref_settings().get("analyze") or {}


def rising_edge_cut_frames(
    frame_diffs: list[float],
    *,
    thresh: float,
    debounce_frames: int,
) -> list[int]:
    """Return rising-edge indices in the differences array supplied by the caller."""
    if not frame_diffs:
        return []
    starts: list[int] = []
    for i in range(1, len(frame_diffs)):
        if frame_diffs[i] <= thresh or frame_diffs[i - 1] > thresh:
            continue
        if starts and i - starts[-1] <= debounce_frames:
            continue
        starts.append(i)
    return starts


def cut_times_from_frame_diffs(
    frame_diffs: list[float],
    *,
    fps: float,
    thresh: float,
    debounce_frames: int,
    duration: float,
) -> list[float]:
    fps = max(float(fps or 30.0), 1.0)
    frames = rising_edge_cut_frames(frame_diffs, thresh=thresh, debounce_frames=debounce_frames)
    cuts: list[float] = []
    for f in frames:
        t = f / fps
        if 0.05 < t < duration - 0.05:
            cuts.append(round(t, 3))
    return sorted(set(cuts))


def _frame_stride(duration: float, cfg: dict[str, Any]) -> int:
    explicit = cfg.get("motion_frame_stride")
    if explicit is not None:
        try:
            return max(1, int(explicit))
        except (TypeError, ValueError):
            pass
    if duration > float(cfg.get("motion_auto_stride_duration_sec") or 120):
        return 2
    return 1


def _frame_times(log: bytes, count: int) -> list[float]:
    """Use the filter's native presentation timestamps, including after subsampling."""
    bases = re.findall(rb"\[Parsed_showinfo_[^\]]+\] config in time_base:\s*(\d+)/(\d+)", log)
    if len(bases) != 1:
        return []
    num, den = map(int, bases[0])
    if not num or not den:
        return []
    ticks = re.findall(rb"\[Parsed_showinfo_[^\]]+\]\s+n:\s*\d+\s+pts:\s*(-?\d+)", log)
    if len(ticks) != count:
        return []
    return [int(tick) * (num / den) for tick in ticks]


def detect_motion_cuts(
    video_path: Path,
    *,
    duration: float,
    fps: float,
) -> list[float]:
    """Detect hard cuts from downscaled grayscale frame-to-frame mean difference."""
    if duration <= 0 or not video_path.is_file():
        return []
    cfg = _analyze_cfg()
    if cfg.get("motion_cuts", True) is False:
        return []

    w = int(cfg.get("motion_scale_w") or 192)
    h = int(cfg.get("motion_scale_h") or 108)
    thresh = float(cfg.get("motion_diff_thresh") or 5.0)
    debounce = int(cfg.get("motion_debounce_frames") or 12)
    stride = _frame_stride(duration, cfg)

    if stride > 1:
        vf = f"scale={w}:{h},select='not(mod(n\\,{stride}))',format=gray"
    else:
        vf = f"scale={w}:{h},format=gray"
    cmd = [
        resolve_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "info",
        "-nostats",
        "-i",
        str(video_path),
        "-map",
        "0:V:0",
        "-an",
        "-vf",
        vf + ",showinfo=checksum=0",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    frame_bytes = w * h
    timeout = min(600, max(60, int(duration * 2)))
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if proc.returncode != 0 or not proc.stdout:
        return []

    raw = proc.stdout
    n_frames = len(raw) // frame_bytes
    if n_frames < 2:
        return []

    times = _frame_times(proc.stderr, n_frames)
    if not times:
        # Let the caller use its scene detector instead of inferring timestamps on VFR.
        return []
    prev: np.ndarray | None = None
    # Entry i describes the change into picture i. Picture zero has no predecessor.
    diffs: list[float] = [0.0]
    for i in range(n_frames):
        chunk = raw[i * frame_bytes : (i + 1) * frame_bytes]
        if len(chunk) < frame_bytes:
            break
        cur = np.frombuffer(chunk, dtype=np.uint8).astype(np.float32)
        if prev is not None:
            diffs.append(float(np.abs(cur - prev).mean()))
        prev = cur

    debounce_eff = max(1, int(round(debounce / stride)))
    frames = rising_edge_cut_frames(diffs, thresh=thresh, debounce_frames=debounce_eff)
    cuts: list[float] = []
    for f in frames:
        t = times[f]
        if 0.05 < t < duration - 0.05:
            # Rounding up a fractional PTS moves the first frame into the previous shot.
            cuts.append(math.floor(t * 1_000_000_000) / 1_000_000_000)
    return sorted(set(cuts))
