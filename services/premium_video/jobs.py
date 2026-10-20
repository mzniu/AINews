"""Premium job stage changes. Rendering and speech stay outside this module."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from services.premium_video.materials import build_story_pack
from services.premium_video.plan import validate_plan
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PresenterProfile, PremiumVideoJob


def narration_total_sec(durations: list[float]) -> float:
    if not durations:
        return 0.0
    return float(sum(durations) + 0.2 * (len(durations) - 1))


def duration_ok(total: float) -> bool:
    return 30.0 <= float(total) <= 60.0


def _load_json(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _timeline(job: PremiumVideoJob) -> dict:
    data = _load_json(job.timeline_json)
    lines = data.get("lines")
    if not isinstance(lines, list):
        data["lines"] = []
    return data


def _save_timeline(job: PremiumVideoJob, data: dict) -> None:
    job.timeline_json = json.dumps(data, ensure_ascii=False)


def invalidate_line(job: PremiumVideoJob, line_id: str) -> None:
    data = _timeline(job)
    for line in data["lines"]:
        if line.get("id") == line_id:
            line["audio_path"] = ""
            line["words"] = []
            line["avatar_path"] = ""
    _save_timeline(job, data)


def invalidate_all_audio(job: PremiumVideoJob) -> None:
    data = _timeline(job)
    for line in data["lines"]:
        line["audio_path"] = ""
        line["words"] = []
        line["avatar_path"] = ""
    job.video_path = ""
    _save_timeline(job, data)


def _loaded_text(materials: dict) -> dict[str, str]:
    loaded = {
        row["id"]: row.get("text") or ""
        for row in materials.get("articles") or []
        if isinstance(row, dict) and row.get("loaded")
    }
    if not materials.get("related_excluded"):
        for row in materials.get("related") or []:
            if isinstance(row, dict) and row.get("loaded") and row.get("text"):
                loaded[str(row.get("story_id") or "")] = row["text"]
    return loaded


def agree(session: Session, job: PremiumVideoJob) -> PremiumVideoJob:
    plan = _load_json(job.plan_json)
    materials = _load_json(job.materials_json)
    passed = {
        row.id
        for row in session.query(PresenterProfile).filter_by(test_status="passed").all()
    }
    errors = validate_plan(
        plan,
        loaded_article_text=_loaded_text(materials),
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=passed,
    )
    if errors:
        job.error = "；".join(errors)
        return job
    job.error = ""
    if job.profile_id != (plan.get("profile_id") or None):
        job.profile_id = plan.get("profile_id") or None
    if job.stage == "plan":
        job.stage = "narration"
        return job
    if job.stage == "narration":
        durations = [float(line.get("duration") or 0) for line in _timeline(job)["lines"]]
        if not duration_ok(narration_total_sec(durations)):
            return job
        on_camera = any(bool(line.get("on_camera")) for line in plan.get("lines") or [])
        job.stage = "avatar" if on_camera else "render"
        return job
    if job.stage == "avatar":
        job.stage = "render"
    return job


def open_or_create(session: Session, entry_article_id: str) -> PremiumVideoJob:
    article = session.get(IngestedArticle, entry_article_id)
    if article is None:
        raise ValueError("稿件不存在")
    query = session.query(PremiumVideoJob).filter(PremiumVideoJob.status == "active")
    if article.story_id:
        query = query.filter(PremiumVideoJob.story_id == article.story_id)
    else:
        query = query.filter(
            PremiumVideoJob.entry_article_id == article.id,
            PremiumVideoJob.story_id.is_(None),
        )
    existing = query.order_by(PremiumVideoJob.created_at.desc()).first()
    if existing is not None:
        return existing
    pack = build_story_pack(session, article.id)
    job = PremiumVideoJob(
        story_id=article.story_id,
        entry_article_id=article.id,
        stage="plan",
        status="active",
        plan_json="{}",
        materials_json=json.dumps(pack, ensure_ascii=False),
    )
    session.add(job)
    session.flush()
    return job


def list_finished(session: Session, story_id: str, limit: int = 8) -> list[PremiumVideoJob]:
    return (
        session.query(PremiumVideoJob)
        .filter(PremiumVideoJob.story_id == story_id, PremiumVideoJob.status != "active")
        .order_by(PremiumVideoJob.created_at.desc())
        .limit(limit)
        .all()
    )
