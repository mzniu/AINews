"""Enqueue and process media generation jobs."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from services.ingestion.media_pipeline_trigger import (
    load_media_pipeline_config,
    should_run_media_pipeline,
    viral_grade_from_article,
)
from services.ingestion.story_primary import check_story_media_pipeline_gate
from src.db.models.ingestion import IngestedArticle, MediaGenerationJob


def has_active_media_job(session: Session, article_id: str) -> bool:
    row = (
        session.query(MediaGenerationJob)
        .filter(
            MediaGenerationJob.article_id == article_id,
            MediaGenerationJob.status.in_(("pending", "running")),
        )
        .first()
    )
    return row is not None


def _pipeline_already_done(article: IngestedArticle, cfg: dict[str, Any]) -> bool:
    if not cfg.get("skip_if_done", True):
        return False
    if article.media_pipeline_status == "succeeded" and article.generated_video_path:
        return True
    if article.video_prep_at and article.media_pipeline_status == "succeeded":
        return True
    return False


def enqueue_media_job(
    session: Session,
    article_id: str,
    *,
    trigger_reason: str,
    final_grade: str,
    final_total: float,
    pipeline_config: dict[str, Any] | None = None,
    force: bool = False,
) -> MediaGenerationJob | None:
    if has_active_media_job(session, article_id):
        return None
    article = session.get(IngestedArticle, article_id)
    if article is None:
        return None
    cfg = load_media_pipeline_config(pipeline_config)
    if not force and _pipeline_already_done(article, cfg):
        return None
    payload: dict[str, Any] = {
        "final_grade": final_grade,
        "final_total": final_total,
    }
    if pipeline_config:
        payload["pipeline_config"] = pipeline_config
    job = MediaGenerationJob(
        article_id=article_id,
        status="pending",
        trigger_reason=trigger_reason,
        payload_json=json.dumps(payload, ensure_ascii=False),
    )
    session.add(job)
    article.media_pipeline_status = "pending"
    session.flush()
    return job


def maybe_enqueue_media_job(
    session: Session,
    article: IngestedArticle,
    *,
    final_grade: str,
    final_total: float,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = load_media_pipeline_config(config)
    viral_grade = viral_grade_from_article(article)
    if not should_run_media_pipeline(
        final_grade=final_grade,
        final_total=final_total,
        config=config,
        viral_grade=viral_grade,
    ):
        return {"skipped": True, "reason": "not_eligible"}
    gate = check_story_media_pipeline_gate(session, article, config=config)
    if gate:
        return gate
    reason = (
        f"grade={final_grade},score={round(final_total, 1)},viral={viral_grade or '-'}"
    )
    job = enqueue_media_job(
        session,
        article.id,
        trigger_reason=reason,
        final_grade=final_grade,
        final_total=final_total,
    )
    if job is None:
        return {"skipped": True, "reason": "already_queued_or_done"}
    return {"enqueued": True, "job_id": job.id, "trigger_reason": reason}


def claim_next_media_job(session: Session) -> MediaGenerationJob | None:
    job = (
        session.query(MediaGenerationJob)
        .filter_by(status="pending")
        .order_by(MediaGenerationJob.created_at.asc())
        .first()
    )
    if job is None:
        return None
    job.status = "running"
    job.started_at = datetime.utcnow()
    session.flush()
    return job


def _sync_article_media_pipeline_if_idle(session: Session, article_id: str) -> None:
    if has_active_media_job(session, article_id):
        return
    article = session.get(IngestedArticle, article_id)
    if article and article.media_pipeline_status in ("pending", "running"):
        article.media_pipeline_status = "failed"


def _parse_job_payload(job: MediaGenerationJob) -> dict[str, Any]:
    if not job.payload_json:
        return {}
    try:
        data = json.loads(job.payload_json)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def retry_media_job(
    session: Session,
    job_id: str,
    *,
    include_story_images: bool = False,
    force_score_images: bool = False,
) -> dict[str, Any]:
    """Enqueue a new pipeline run for the same article as a finished or stale job."""
    from services.ingestion.media_pipeline import article_has_persisted_video_draft
    from services.ingestion.media_pipeline_trigger import build_manual_media_retry_config

    job = session.get(MediaGenerationJob, job_id)
    if job is None:
        return {"ok": False, "reason": "not_found"}
    if job.status in ("pending", "running"):
        return {"ok": False, "reason": "still_active", "status": job.status}

    article = session.get(IngestedArticle, job.article_id)
    if article is None:
        return {"ok": False, "reason": "article_not_found"}

    if has_active_media_job(session, article.id):
        return {
            "ok": True,
            "already_running": True,
            "article_id": article.id,
            "source_job_id": job_id,
        }

    payload = _parse_job_payload(job)
    pipeline_config = payload.get("pipeline_config")
    if not isinstance(pipeline_config, dict):
        pipeline_config = build_manual_media_retry_config(
            include_story_images=include_story_images,
            has_video_draft=article_has_persisted_video_draft(article),
            force_score_images=force_score_images,
        )
    else:
        pipeline_config = dict(pipeline_config)
        pipeline_config["skip_if_done"] = False
        if include_story_images:
            pipeline_config["include_story_images"] = True
            pipeline_config["select_top_by_rank"] = True
        if force_score_images:
            pipeline_config["force_score_images"] = True

    final_grade = str(payload.get("final_grade") or article.score_grade or "C")
    try:
        final_total = float(payload.get("final_total", article.score_total or 0))
    except (TypeError, ValueError):
        final_total = float(article.score_total or 0)

    new_job = enqueue_media_job(
        session,
        article.id,
        trigger_reason=f"retry_job:{job_id[:8]}",
        final_grade=final_grade,
        final_total=final_total,
        pipeline_config=pipeline_config,
        force=True,
    )
    if new_job is None:
        return {"ok": False, "reason": "enqueue_failed", "article_id": article.id}
    return {
        "ok": True,
        "job_id": new_job.id,
        "article_id": article.id,
        "source_job_id": job_id,
        "already_running": False,
    }


def cancel_media_job(session: Session, job_id: str) -> dict[str, Any]:
    """Cancel a pending or running job (running pipeline may still finish in background)."""
    job = session.get(MediaGenerationJob, job_id)
    if job is None:
        return {"ok": False, "reason": "not_found"}
    if job.status not in ("pending", "running"):
        return {"ok": False, "reason": "not_active", "status": job.status}
    was_running = job.status == "running"
    article_id = job.article_id
    job.status = "failed"
    job.finished_at = datetime.utcnow()
    job.error_message = "用户取消"
    _sync_article_media_pipeline_if_idle(session, article_id)
    session.flush()
    return {"ok": True, "job_id": job_id, "article_id": article_id, "was_running": was_running}


def _error_from_pipeline_result(result: dict[str, Any] | None) -> str | None:
    if not result:
        return None
    errors = result.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0]
        return str(first).strip() or None
    raw = result.get("error")
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def mark_media_job_finished(
    session: Session,
    job: MediaGenerationJob,
    *,
    success: bool,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    if job.status != "running":
        return
    job.status = "succeeded" if success else "failed"
    job.finished_at = datetime.utcnow()
    if error is None and not success:
        error = _error_from_pipeline_result(result)
    job.error_message = error
    if result is not None:
        job.payload_json = json.dumps(result, ensure_ascii=False)
    session.flush()


def process_next_media_job(session: Session) -> dict[str, Any] | None:
    job = claim_next_media_job(session)
    if job is None:
        return None
    job_id = job.id
    article_id = job.article_id
    session.commit()

    from services.ingestion.media_pipeline import run_media_pipeline

    try:
        payload: dict[str, Any] = {}
        if job.payload_json:
            try:
                payload = json.loads(job.payload_json)
            except json.JSONDecodeError:
                payload = {}
        pipeline_config = payload.get("pipeline_config")
        result = run_media_pipeline(session, article_id, config=pipeline_config)
        job = session.get(MediaGenerationJob, job_id)
        if job is None:
            raise ValueError(f"Media job not found after pipeline: {job_id}")
        if job.status != "running":
            logger.info(
                f"media job {job_id} status={job.status} after pipeline; skip finish update"
            )
            session.commit()
            return {
                "job_id": job_id,
                "article_id": article_id,
                "success": False,
                "skipped": True,
                "reason": job.error_message or job.status,
            }
        mark_media_job_finished(session, job, success=bool(result.get("success")), result=result)
        session.commit()
        return {"job_id": job_id, "article_id": article_id, **result}
    except Exception as exc:
        logger.exception(f"media job {job_id} failed: {exc}")
        job = session.get(MediaGenerationJob, job_id)
        if job is not None:
            mark_media_job_finished(session, job, success=False, error=str(exc))
        article = session.get(IngestedArticle, article_id)
        if article:
            article.media_pipeline_status = "failed"
        session.commit()
        return {"job_id": job_id, "success": False, "error": str(exc)}
