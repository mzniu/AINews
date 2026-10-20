"""Quality check for a finished premium video. A failed check still keeps the file."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from services.premium_video.render_props import build_narrated_cut_props, render_narrated_cut
from src.db.models.premium_video import PremiumVideoJob


def assess(path, *, probe, silence, loudness) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    try:
        info = probe(path) or {}
    except Exception:
        return {"ok": False, "errors": ["无法解码"], "warnings": []}
    if int(info.get("width") or 0) != 1080 or int(info.get("height") or 0) != 1920:
        errors.append("画面不是 1080x1920")
    if float(info.get("fps") or 0) != 24:
        errors.append("帧率不是 24")
    duration = float(info.get("duration") or 0)
    if duration < 30 or duration > 60:
        errors.append("时长不在 30 到 60 秒")
    if silence(path):
        errors.append("成片是静音")
    try:
        level = float(loudness(path))
        if abs(level - (-16)) > 3:
            warnings.append(f"响度 {level} LUFS 偏离 -16")
    except Exception:
        warnings.append("没有测到响度")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def apply_assessment(job: PremiumVideoJob, result: dict) -> None:
    job.qa_json = json.dumps(result, ensure_ascii=False)
    job.status = "ready" if result.get("ok") else "qa_failed"


def _production_probe(path: str) -> dict:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,r_frame_rate",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            path,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout or "{}")
    stream = (payload.get("streams") or [{}])[0]
    rate = str(stream.get("r_frame_rate") or "0/1")
    num, den = rate.split("/")
    fps = float(num) / float(den or 1)
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": fps,
        "duration": float((payload.get("format") or {}).get("duration") or 0),
    }


def _production_silence(path: str) -> bool:
    result = subprocess.run(
        ["ffmpeg", "-i", path, "-af", "silencedetect=n=-50dB:d=0.5", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    log = (result.stderr or "") + (result.stdout or "")
    return "silence_start" in log


def _production_loudness(path: str) -> float:
    result = subprocess.run(
        ["ffmpeg", "-i", path, "-af", "ebur128", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    log = result.stderr or ""
    for line in reversed(log.splitlines()):
        if "I:" in line and "LUFS" in line:
            token = line.split("I:", 1)[1].split("LUFS", 1)[0].strip()
            return float(token)
    raise RuntimeError("没有测到响度")


def apply_render(session, job: PremiumVideoJob) -> None:
    props = build_narrated_cut_props(job)
    output = Path(tempfile.mkdtemp()) / f"{job.id}.mp4"
    render_narrated_cut(props, output)
    job.video_path = str(output)
    result = assess(
        str(output),
        probe=_production_probe,
        silence=_production_silence,
        loudness=_production_loudness,
    )
    result["clean_notes"] = props.get("clean_notes") or []
    apply_assessment(job, result)
