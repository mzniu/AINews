"""Recover ingestion jobs and crawl runs stuck in running state."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from services.ingestion.db_retry import run_with_sqlite_retry
from src.db.models.ingestion import CrawlRun, IngestionJob, IngestionSource, MediaGenerationJob

DEFAULT_STALE_MINUTES = 30
DEFAULT_MEDIA_STALE_MINUTES = 120


def _last_activity(heartbeat_at: datetime | None, started_at: datetime | None, created_at: datetime | None = None) -> datetime | None:
    return heartbeat_at or started_at or created_at


def touch_crawl_heartbeat(session: Session, *, job_id: str | None, run_id: str | None) -> None:
    """Record that the crawl thread is still working, so a long run is not recycled."""
    now = datetime.utcnow()
    if job_id:
        job = session.get(IngestionJob, job_id)
        if job is not None and job.status == "running":
            job.heartbeat_at = now
    if run_id:
        run = session.get(CrawlRun, run_id)
        if run is not None and run.status == "running":
            run.heartbeat_at = now


def _recover_stale_crawl_runs(session: Session, *, now: datetime, cutoff: datetime) -> int:
    updated = 0
    stuck_runs = (
        session.query(CrawlRun)
        .filter_by(status="running")
        .filter(CrawlRun.started_at < cutoff)
        .all()
    )
    for run in stuck_runs:
        if (_last_activity(run.heartbeat_at, run.started_at) or now) >= cutoff:
            continue
        run.status = "failed"
        run.finished_at = now
        run.error_message = run.error_message or "抓取运行超时或 worker 异常退出，已自动回收"
        source = session.get(IngestionSource, run.source_id)
        if source:
            source.last_run_at = now
            source.last_error = run.error_message
        updated += 1
    return updated


def recover_stale_media_jobs(
    session: Session, *, stale_minutes: int = DEFAULT_MEDIA_STALE_MINUTES
) -> int:
    """Mark media jobs stuck in running (worker died mid-pipeline) as failed."""
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=stale_minutes)
    updated = 0
    stuck = (
        session.query(MediaGenerationJob)
        .filter_by(status="running")
        .filter(MediaGenerationJob.started_at < cutoff)
        .all()
    )
    for job in stuck:
        job.status = "failed"
        job.finished_at = now
        job.error_message = job.error_message or "出片任务超时或 worker 异常退出，已自动回收"
        updated += 1
    if updated:
        run_with_sqlite_retry(lambda: session.commit())
    return updated


def recover_stale_jobs(session: Session, *, stale_minutes: int = DEFAULT_STALE_MINUTES) -> int:
    """Reconcile running jobs / crawl runs or mark stale ones failed."""
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=stale_minutes)
    updated = 0

    running_jobs = session.query(IngestionJob).filter_by(status="running").all()
    for job in running_jobs:
        crawl_run = (
            session.query(CrawlRun)
            .filter_by(job_id=job.id)
            .order_by(CrawlRun.started_at.desc())
            .first()
        )
        if crawl_run and crawl_run.finished_at:
            job.status = "succeeded" if crawl_run.status in {"succeeded", "partial"} else "failed"
            job.finished_at = crawl_run.finished_at
            job.payload_json = crawl_run.stats_json or job.payload_json
            if job.status == "failed" and crawl_run.error_message:
                job.error_message = crawl_run.error_message
            updated += 1
            continue

        anchor = _last_activity(job.heartbeat_at, job.started_at, job.created_at)
        if anchor and anchor < cutoff:
            job.status = "failed"
            job.finished_at = now
            job.error_message = job.error_message or "任务超时或 worker 未运行，已自动回收"
            updated += 1

    updated += _recover_stale_crawl_runs(session, now=now, cutoff=cutoff)

    if updated:
        run_with_sqlite_retry(lambda: session.commit())
    return updated
