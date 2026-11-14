"""HTTP API for premium video jobs."""
from __future__ import annotations

import json
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.premium_video.dsh_runner import run_director
from services.premium_video.jobs import agree, list_finished, open_or_create
from services.premium_video.plan import validate_plan
from services.premium_video.turns import handle_text
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PresenterProfile, PremiumVideoJob, PremiumVideoMessage

router = APIRouter(prefix="/api/premium-videos", tags=["精品视频"])

_BUSY: set[str] = set()


def job_is_busy(job_id: str) -> bool:
    return job_id in _BUSY


@contextmanager
def busy(job_id: str):
    _BUSY.add(job_id)
    try:
        yield
    finally:
        _BUSY.discard(job_id)


class CreateJob(BaseModel):
    article_id: str


class UserText(BaseModel):
    text: str


class PlanBody(BaseModel):
    profile_id: str = ""
    lines: list[dict]


def get_db():
    from src.db.engine import get_session_factory

    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _job_payload(job: PremiumVideoJob) -> dict:
    return {
        "id": job.id,
        "story_id": job.story_id,
        "entry_article_id": job.entry_article_id,
        "stage": job.stage,
        "status": job.status,
        "plan_json": job.plan_json,
        "profile_id": job.profile_id,
        "materials_json": job.materials_json,
        "timeline_json": job.timeline_json,
        "video_path": job.video_path,
        "qa_json": job.qa_json,
        "error": job.error,
        "mode": job.mode or "execute",
        "created_at": job.created_at.isoformat() if job.created_at else "",
    }


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def agree_enabled(db, job: PremiumVideoJob) -> bool:
    plan = _load(job.plan_json)
    materials = _load(job.materials_json)
    passed = {row.id for row in db.query(PresenterProfile).filter_by(test_status="passed").all()}
    loaded = {
        row["id"]: row.get("text") or ""
        for row in materials.get("articles") or []
        if isinstance(row, dict) and row.get("loaded")
    }
    errors = validate_plan(
        plan,
        loaded_article_text=loaded,
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=passed,
    )
    return not any("试听已通过" in item for item in errors)


def _active_job(db, story_id: str | None, article_id: str | None) -> PremiumVideoJob | None:
    query = db.query(PremiumVideoJob).filter(PremiumVideoJob.status == "active")
    if story_id:
        query = query.filter(PremiumVideoJob.story_id == story_id)
    elif article_id:
        query = query.filter(PremiumVideoJob.entry_article_id == article_id, PremiumVideoJob.story_id.is_(None))
    else:
        return None
    return query.order_by(PremiumVideoJob.created_at.desc()).first()


@router.post("")
def create_job(payload: CreateJob, db=Depends(get_db)):
    article = db.get(IngestedArticle, payload.article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    existing = _active_job(db, article.story_id, article.id)
    job = open_or_create(db, article.id)
    return {"job_id": job.id, "created": existing is None}


@router.get("")
def list_jobs(story_id: str = "", db=Depends(get_db)):
    rows = list_finished(db, story_id) if story_id else []
    active = _active_job(db, story_id, None) if story_id else None
    return {
        "jobs": [_job_payload(row) for row in rows],
        "active_job_id": active.id if active is not None else "",
    }


@router.get("/works")
def get_works(db=Depends(get_db)):
    from services.premium_video.jobs import list_agent_works

    return {"works": list_agent_works(db)}


@router.put("/{job_id}/plan")
def put_plan(job_id: str, payload: PlanBody, db=Depends(get_db)):
    from services.premium_video.jobs import save_plan

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    errors = save_plan(db, job, payload.lines, payload.profile_id)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))
    return {"plan_json": job.plan_json, "agree_enabled": agree_enabled(db, job)}


@router.get("/{job_id}")
def get_job(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    messages = (
        db.query(PremiumVideoMessage)
        .filter_by(job_id=job.id)
        .order_by(PremiumVideoMessage.created_at.asc())
        .all()
    )
    return {
        "job": _job_payload(job),
        "agree_enabled": agree_enabled(db, job),
        "messages": [
            {"id": row.id, "role": row.role, "stage": row.stage, "body": row.body, "card_json": row.card_json}
            for row in messages
        ],
    }


@router.post("/{job_id}/messages")
def post_message(job_id: str, payload: UserText, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job_is_busy(job.id):
        raise HTTPException(status_code=409, detail="这一步还在进行")
    with busy(job.id):
        message = handle_text(db, job, payload.text, runner=run_director)
    return {"message": {"role": message.role, "body": message.body, "stage": message.stage}}


@router.post("/{job_id}/agree")
def post_agree(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job_is_busy(job.id):
        raise HTTPException(status_code=409, detail="这一步还在进行")
    previous = job.stage
    with busy(job.id):
        agree(db, job)
        _after_agree(db, job, previous)
    return {"stage": job.stage, "status": job.status, "error": job.error, "agree_enabled": agree_enabled(db, job)}


def _load_optional(name: str):
    try:
        from importlib import import_module

        return import_module(f"services.premium_video.{name}")
    except ImportError:
        return None


def _after_agree(db, job: PremiumVideoJob, previous: str) -> None:
    if job.error:
        return
    if previous == "plan" and job.stage == "narration":
        module = _load_optional("narration")
        if module is not None and hasattr(module, "apply_narration"):
            module.apply_narration(db, job)
    if previous == "narration" and job.stage == "avatar":
        module = _load_optional("avatar")
        if module is not None and hasattr(module, "apply_avatar"):
            module.apply_avatar(db, job)
    if previous != "render" and job.stage == "render":
        module = _load_optional("qa")
        if module is not None and hasattr(module, "apply_render"):
            module.apply_render(db, job)


@router.post("/{job_id}/abandon")
def post_abandon(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status == "active":
        job.status = "abandoned"
    return {"status": job.status}
