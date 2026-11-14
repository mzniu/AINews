"""Premium job stage changes. Rendering and speech stay outside this module."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from services.premium_video.materials import build_story_pack
from services.premium_video.plan import validate_plan
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PresenterProfile, PremiumVideoJob


STATUS_LABEL = {
    "active": "制作中",
    "ready": "已完成",
    "qa_failed": "质检未过",
    "abandoned": "已放弃",
}
STAGE_LABEL = {
    "plan": "计划",
    "narration": "配音",
    "avatar": "数字人",
    "render": "成片",
}


def touch(job: PremiumVideoJob) -> None:
    job.updated_at = datetime.utcnow()


def list_agent_works(session: Session) -> list[dict]:
    rows = session.query(PremiumVideoJob).all()
    rows.sort(key=lambda job: job.updated_at or job.created_at or datetime.min, reverse=True)
    works = []
    for job in rows:
        article = session.get(IngestedArticle, job.entry_article_id)
        works.append({
            "id": job.id,
            "title": article.title if article is not None and article.title else "未选素材",
            "status": job.status,
            "status_label": STATUS_LABEL.get(job.status, job.status),
            "stage": job.stage,
            "stage_label": STAGE_LABEL.get(job.stage, job.stage),
            "mode": job.mode or "execute",
            "entry_article_id": job.entry_article_id,
        })
    return works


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
        mode="execute",
    )
    touch(job)
    session.add(job)
    session.flush()
    return job


def save_plan(session: Session, job: PremiumVideoJob, lines: list, profile_id: str) -> list[str]:
    from services.premium_video.profiles import split_passed_profiles

    materials = _load_json(job.materials_json)
    plan = {"profile_id": profile_id or None, "lines": lines}
    avatar_ids, voice_ids = split_passed_profiles(session)
    errors = validate_plan(
        plan,
        loaded_article_text=_loaded_text(materials),
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=avatar_ids,
        voice_only_profile_ids=voice_ids,
    )
    if errors:
        return errors
    job.plan_json = json.dumps(plan, ensure_ascii=False)
    job.profile_id = profile_id or None
    job.error = ""
    touch(job)
    return []


def list_finished(session: Session, story_id: str, limit: int = 8) -> list[PremiumVideoJob]:
    return (
        session.query(PremiumVideoJob)
        .filter(PremiumVideoJob.story_id == story_id, PremiumVideoJob.status != "active")
        .order_by(PremiumVideoJob.created_at.desc())
        .limit(limit)
        .all()
    )
