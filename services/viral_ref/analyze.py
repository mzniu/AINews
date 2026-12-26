from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from services.viral_ref.checkpoint import AnalysisCheckpoint
from services.viral_ref.ffprobe_util import FfprobeError, probe_video
from services.viral_ref.motion_cuts import detect_motion_cuts
from services.viral_ref.settings import load_viral_ref_settings
from src.utils.paths import path_relative_to_data
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe

_DEFAULT_SEGMENT_SEC = 3.5
_SCENE_THRESHOLD = 0.32


def _ffmpeg_bin() -> str:
    return resolve_ffmpeg_exe()


def _scene_threshold() -> float:
    try:
        return float((load_viral_ref_settings().get("analyze") or {}).get("scene_threshold") or _SCENE_THRESHOLD)
    except (TypeError, ValueError):
        return _SCENE_THRESHOLD


def _fallback_segment_sec() -> float:
    try:
        return float((load_viral_ref_settings().get("analyze") or {}).get("fallback_segment_sec") or _DEFAULT_SEGMENT_SEC)
    except (TypeError, ValueError):
        return _DEFAULT_SEGMENT_SEC


def _extract_keyframes(video_path: Path, segments: list[dict[str, Any]], *, fps: float = 30.0,
                       checkpoint: AnalysisCheckpoint | None = None) -> None:
    cfg = load_viral_ref_settings().get("analyze") or {}
    if not cfg.get("extract_keyframes", True):
        return
    frames_dir = checkpoint.frames_dir if checkpoint else video_path.parent / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    fps = max(float(fps or 30.0), 1.0)
    lead_sec = float(cfg.get("keyframe_lead_frames") or 3.0) / fps
    done = set(checkpoint.data["frames"]) if checkpoint else set()
    for seg in segments:
        idx = int(seg.get("index") or 0)
        out = frames_dir / f"seg_{idx:02d}.jpg"
        if idx in done and out.is_file() and out.stat().st_size:
            seg["keyframe_rel"] = path_relative_to_data(out)
            continue
        if checkpoint:
            checkpoint.progress(f"提取关键帧 {idx + 1}/{len(segments)}")
        start = float(seg.get("start_sec") or 0)
        end = float(seg.get("end_sec") or start)
        mid = (start + end) / 2.0
        ss = max(start, end - lead_sec) if end - start > lead_sec + 0.05 else mid
        tmp = out.with_suffix(".tmp.jpg")
        tmp.unlink(missing_ok=True)
        cmd = [
            _ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            str(max(0.0, ss)),
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-y",
            str(tmp),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size:
            tmp.replace(out)
            seg["keyframe_rel"] = path_relative_to_data(out)
            if checkpoint:
                done.add(idx)
                checkpoint.save(frames=sorted(done))


def _detect_scene_cuts(video_path: Path, duration: float) -> list[float]:
    """Return cut timestamps in seconds (excluding 0 and duration)."""
    if duration <= 0:
        return []
    cmd = [
        _ffmpeg_bin(),
        "-hide_banner",
        "-i",
        str(video_path),
        "-filter:v",
        f"select='gt(scene,{_scene_threshold()})',metadata=print",
        "-an",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    cuts: list[float] = []
    for line in (proc.stderr or "").splitlines():
        match = re.search(r"pts_time:([0-9.]+)", line)
        if not match:
            continue
        try:
            t = float(match.group(1))
        except ValueError:
            continue
        if 0.05 < t < duration - 0.05:
            cuts.append(t)
    return sorted(set(cuts))


def _segments_from_cuts(duration: float, cuts: list[float]) -> list[dict[str, Any]]:
    boundaries = [0.0] + cuts + [duration]
    segments: list[dict[str, Any]] = []
    for idx in range(len(boundaries) - 1):
        start = boundaries[idx]
        end = boundaries[idx + 1]
        if end - start < 0.2:
            continue
        role = "hook" if idx == 0 and end - start <= 5.0 else "body"
        if idx == len(boundaries) - 2 and end - start <= 4.0:
            role = "cta"
        segments.append(
            {
                "index": len(segments),
                "start_sec": start,
                "end_sec": round(end, 3) if end == duration else end,
                "duration_sec": round(end - start, 3),
                "role": role,
                "visual_type": "unknown",
            }
        )
    return segments


def _segments_fixed(duration: float, *, chunk_sec: float) -> list[dict[str, Any]]:
    if duration <= 0:
        return []
    segments: list[dict[str, Any]] = []
    start = 0.0
    while start < duration - 0.05:
        end = min(duration, start + chunk_sec)
        idx = len(segments)
        role = "hook" if idx == 0 else ("cta" if end >= duration - 0.1 else "body")
        segments.append(
            {
                "index": idx,
                "start_sec": round(start, 3),
                "end_sec": round(end, 3),
                "duration_sec": round(end - start, 3),
                "role": role,
                "visual_type": "unknown",
            }
        )
        start = end
    return segments


def build_blueprint(video_path: Path, *, checkpoint: AnalysisCheckpoint | None = None) -> dict[str, Any]:
    blueprint = checkpoint.data.get("blueprint") if checkpoint else None
    if not blueprint:
        blueprint = _cut_video(video_path)
        if checkpoint:
            checkpoint.save(blueprint=blueprint)
    segments = [dict(seg) for seg in blueprint["segments"]]
    _extract_keyframes(video_path, segments, fps=float(blueprint.get("fps") or 30.0), checkpoint=checkpoint)
    return {**blueprint, "segments": segments}


def _cut_video(video_path: Path) -> dict[str, Any]:
    try:
        meta = probe_video(str(video_path))
    except FfprobeError as exc:
        raise ValueError(str(exc)) from exc

    duration = float(meta.get("duration_sec") or 0)
    limit = float(load_viral_ref_settings()["upload"].get("max_duration_sec", 600))
    if not duration or not meta.get("width"):
        raise ValueError("未找到可播放的视频轨道")
    if duration > limit:
        raise ValueError(f"参考片超过 {limit:g} 秒，请先截取需要拆解的部分")
    fps = float(meta.get("fps") or 30.0)
    analyzer = "motion_diff_v1"
    notes = [
        "按画面变化检测切点，分镜作用可人工修订。",
        "role 为启发式标签（hook/body/cta），可在 UI 中编辑。",
    ]

    cuts = detect_motion_cuts(video_path, duration=duration, fps=fps)
    segments = _segments_from_cuts(duration, cuts)
    if len(segments) < 2:
        cuts = _detect_scene_cuts(video_path, duration)
        segments = _segments_from_cuts(duration, cuts)
        analyzer = "ffmpeg_scene_v1"
        notes.insert(0, "帧差切分过少，已回退 ffmpeg scene 检测。")
    if len(segments) < 2:
        segments = _segments_fixed(duration, chunk_sec=_fallback_segment_sec())
        analyzer = "fixed_chunk_v1"
        notes.insert(0, "无有效切点，已按固定时长切段。")

    return {
        "version": 1,
        "analyzer": analyzer,
        "duration_sec": round(duration, 3),
        "width": meta.get("width"),
        "height": meta.get("height"),
        "fps": meta.get("fps"),
        "segment_count": len(segments),
        "segments": segments,
        "notes": notes,
    }
