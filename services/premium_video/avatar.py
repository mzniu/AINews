"""On-camera lines. One lip-sync call at a time, then trim to the spoken duration."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from src.db.models.premium_video import PresenterProfile, PremiumVideoJob


def render_avatar_lines(lines, timeline, profile, *, run_ai, probe_duration, trim) -> list[dict]:
    spoken = {row.get("id"): row for row in (timeline or {}).get("lines") or []}
    rows = []
    for line in lines or []:
        if not line.get("on_camera"):
            continue
        audio = spoken.get(line.get("id")) or {}
        raw = run_ai(
            engine=(profile or {}).get("resolved_engine") or "",
            avatar=(profile or {}).get("avatar_path") or "",
            audio=audio.get("audio_path") or "",
            batch_size=(profile or {}).get("batch_size") or 4,
            use_super_resolution=bool((profile or {}).get("use_super_resolution")),
        )
        needed = float(audio.get("duration") or 0)
        clipped = trim(raw, needed)
        if float(probe_duration(clipped)) < needed:
            rows.append({"id": line.get("id"), "avatar_path": "", "error": "口型短于配音"})
        else:
            rows.append({"id": line.get("id"), "avatar_path": clipped, "error": ""})
    return rows


def production_run_ai(*, engine: str, avatar: str, audio: str, batch_size: int, use_super_resolution: bool) -> str:
    from services.lip_sync.engine_manager import lip_sync_engine_manager

    output = Path(tempfile.mkdtemp()) / "avatar.mp4"
    lip_sync_engine_manager.run_ai(
        avatar_path=Path(avatar),
        audio_path=Path(audio),
        output_path=output,
        task=None,
        batch_size=int(batch_size or 4),
        use_super_resolution=bool(use_super_resolution),
        engine_preference=engine or "auto",
    )
    return str(output)


def production_trim(src: str, seconds: float) -> str:
    dest = Path(tempfile.mkdtemp()) / "trim.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-i", src, "-t", f"{float(seconds):.3f}", "-c", "copy", str(dest)],
        check=True,
        capture_output=True,
    )
    return str(dest)


def production_probe_duration(path: str) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip() or 0)


def apply_avatar(session: Session, job: PremiumVideoJob) -> None:
    plan = json.loads(job.plan_json or "{}")
    timeline = json.loads(job.timeline_json or "{}")
    profile = {}
    if job.profile_id:
        row = session.get(PresenterProfile, job.profile_id)
        if row is not None:
            profile = {
                "avatar_path": row.avatar_path,
                "resolved_engine": row.resolved_engine,
                "batch_size": row.batch_size,
                "use_super_resolution": row.use_super_resolution,
            }
    rendered = render_avatar_lines(
        plan.get("lines") or [],
        timeline,
        profile,
        run_ai=production_run_ai,
        probe_duration=production_probe_duration,
        trim=production_trim,
    )
    by_id = {row["id"]: row for row in rendered}
    for line in timeline.get("lines") or []:
        match = by_id.get(line.get("id"))
        if match is None:
            continue
        line["avatar_path"] = match["avatar_path"]
        line["avatar_error"] = match["error"]
    job.timeline_json = json.dumps(timeline, ensure_ascii=False)
    errors = [row["error"] for row in rendered if row.get("error")]
    if errors:
        job.stage = "avatar"
        job.error = "；".join(errors)
