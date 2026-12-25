"""Run narration, avatar, and render after a stage is agreed."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from src.db.models.premium_video import PremiumVideoJob, PremiumVideoMessage


def _load_optional(name: str):
    try:
        from importlib import import_module

        return import_module(f"services.premium_video.{name}")
    except ImportError:
        return None


def _timeline_lines(job: PremiumVideoJob) -> list:
    try:
        data = json.loads(job.timeline_json or "{}")
    except json.JSONDecodeError:
        return []
    lines = data.get("lines")
    return lines if isinstance(lines, list) else []


def _has_audio(job: PremiumVideoJob) -> bool:
    return any(isinstance(line, dict) and line.get("audio_path") for line in _timeline_lines(job))


def _narration_notice(job: PremiumVideoJob) -> str:
    if job.error:
        return job.error
    if job.stage != "narration":
        return ""
    if not _has_audio(job):
        return "配音还没有开始"
    from services.premium_video.jobs import narration_total_sec

    total = narration_total_sec([
        float(line.get("duration") or 0)
        for line in _timeline_lines(job)
        if isinstance(line, dict)
    ])
    seconds = int(round(total))
    return f"配音已生成，一共 {seconds} 秒。可以同意进入下一步。"


def _remember(session: Session, job: PremiumVideoJob, body: str) -> None:
    if not body:
        return
    session.add(PremiumVideoMessage(
        job_id=job.id,
        role="agent",
        stage=job.stage,
        body=body,
        card_json="",
    ))


def advance_after_agree(session: Session, job: PremiumVideoJob, previous: str) -> str:
    if job.error:
        return job.error
    from services.premium_video.jobs import narration_matches_plan

    ran_narration = False
    ran_avatar = False
    needs_narration = job.stage == "narration" and (
        previous == "plan" or not narration_matches_plan(job) or not _has_audio(job)
    )
    if needs_narration:
        module = _load_optional("narration")
        if module is not None and hasattr(module, "apply_narration"):
            module.apply_narration(session, job)
            ran_narration = True
    if job.stage == "avatar":
        from services.premium_video.jobs import production_mode_for_job
        from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE

        digital_news = production_mode_for_job(job) == DIGITAL_HUMAN_NEWS_MODE
        module = _load_optional("avatar")
        if (previous == "narration" or digital_news) and module is not None and hasattr(module, "apply_avatar"):
            module.apply_avatar(session, job)
            ran_avatar = True
            if job.error:
                return job.error
            if digital_news and previous == "render":
                job.stage = "render"
    needs_render = job.stage == "render" and (
        previous != "render"
        or ran_avatar
        or not (job.video_path or "").strip()
        or job.status == "qa_failed"
    )
    if needs_render:
        module = _load_optional("qa")
        if module is not None and hasattr(module, "apply_render"):
            try:
                module.apply_render(session, job)
            except (RuntimeError, OSError) as exc:
                job.error = str(exc)
                return job.error
    notice = _narration_notice(job) if ran_narration or job.stage == "narration" else ""
    if ran_narration:
        _remember(session, job, notice)
    return notice
