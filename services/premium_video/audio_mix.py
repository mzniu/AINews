"""Build a deterministic Remotion volume curve for the digital news music bed."""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

from src.utils.audio_loudness import measure_loudness


def news_bgm_base_volume(narration: str, music: str, *, duration: float, duck_db: float) -> float:
    """Keep music about 9 LU under speech, even for heavily mastered reference tracks."""
    ceiling = 0.28
    if not Path(narration).is_file() or not Path(music).is_file():
        return ceiling
    try:
        voice_lufs = measure_loudness(narration)
        music_lufs = measure_loudness(music, duration=duration)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return ceiling
    if not all(math.isfinite(value) and value > -65 for value in (voice_lufs, music_lufs)):
        return ceiling
    base_db = voice_lufs - 9.0 - music_lufs - duck_db
    return min(ceiling, 10 ** (base_db / 20))


def build_bgm_volume_curve(
    clips: list[dict],
    *,
    duration: float,
    fps: int,
    base_volume: float = 0.24,
    duck_db: float = -6.0,
    fade_seconds: float = 0.35,
) -> dict[str, list[float] | list[int]]:
    """Return frame keyframes with voice ducking and short fades at transitions."""
    frame_rate = max(1, int(fps or 24))
    duration_seconds = float(duration or 0)
    duration_frames = max(0, round(duration_seconds * frame_rate))
    if not math.isfinite(duration_seconds) or duration_frames <= 0:
        return {"frames": [0], "volumes": [0.0]}

    fade = max(0.0, float(fade_seconds))
    ducked_volume = max(0.0, float(base_volume)) * (10 ** (float(duck_db) / 20))
    voice_spans: list[tuple[float, float]] = []
    for clip in clips or []:
        if not isinstance(clip, dict) or not clip.get("audio_path"):
            continue
        try:
            start = float(clip.get("start") or 0)
            line_duration = float(clip.get("duration") or 0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(start) or not math.isfinite(line_duration) or start < 0 or line_duration <= 0:
            continue
        end = min(duration_seconds, start + line_duration)
        if start < duration_seconds and end > start:
            voice_spans.append((start, end))

    voice_spans.sort()
    merged: list[tuple[float, float]] = []
    merge_gap = fade * 2
    for start, end in voice_spans:
        if merged and start - merged[-1][1] <= merge_gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    event_times = {0.0, duration_seconds}
    if fade:
        event_times.update({min(duration_seconds, fade), max(0.0, duration_seconds - fade)})
    for start, end in merged:
        event_times.update({max(0.0, start - fade), start, end, min(duration_seconds, end + fade)})

    def state_volume(time: float) -> float:
        for start, end in merged:
            if start - fade <= time < start and fade:
                ratio = (time - (start - fade)) / fade
                return float(base_volume) + (ducked_volume - float(base_volume)) * ratio
            if start <= time < end:
                return ducked_volume
            if end <= time < end + fade and fade:
                ratio = (time - end) / fade
                return ducked_volume + (float(base_volume) - ducked_volume) * ratio
        return max(0.0, float(base_volume))

    frames: list[int] = []
    volumes: list[float] = []
    for time in sorted(event_times):
        frame = max(0, min(duration_frames, round(time * frame_rate)))
        envelope = 1.0
        if fade:
            envelope = min(1.0, time / fade, (duration_seconds - time) / fade)
        envelope = max(0.0, envelope)
        volume = max(0.0, state_volume(time) * envelope)
        if frames and frame == frames[-1]:
            volumes[-1] = round(volume, 6)
        else:
            frames.append(frame)
            volumes.append(round(volume, 6))
    return {"frames": frames, "volumes": volumes}
