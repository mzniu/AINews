"""Enqueue ingestion crawl jobs with SQLite-safe writes."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import case
from sqlalchemy.orm import Session

from services.ingestion.db_retry import serialized_sqlite_write
from services.ingestion.job_recovery import recover_stale_jobs
from src.db.models.ingestion import IngestionJob

_DISCOVERY_JOB_TYPES = ("hot_radar_discovery", "article_recrawl")
_SOURCE_CRAWL_JOB_TYPES = ("scheduled", "manual")
# Discovery is allowed to jump the queue briefly; after this, starved source crawls go first.
SOURCE_CRAWL_PRIORITY_AFTER_SEC = 90


def claim_next_ingestion_job(session: Session) -> IngestionJob | None:
    """Claim the next pending job. Overdue source crawls outrank hot-radar discovery."""
    recover_stale_jobs(session)
    running_source_ids = [
        row[0]
        for row in session.query(IngestionJob.source_id)
        .filter(IngestionJob.status == "running")
        .distinct()
    ]
    cutoff = datetime.utcnow() - timedelta(seconds=SOURCE_CRAWL_PRIORITY_AFTER_SEC)
    query = session.query(IngestionJob).filter(IngestionJob.status == "pending")
    if running_source_ids:
        query = query.filter(IngestionJob.source_id.notin_(running_source_ids))
    job = query.order_by(
        case(
            (
                (IngestionJob.job_type.in_(_SOURCE_CRAWL_JOB_TYPES))
                & (IngestionJob.created_at <= cutoff),
                0,
            ),
            (IngestionJob.job_type.in_(_DISCOVERY_JOB_TYPES), 1),
            else_=2,
        ),
        IngestionJob.created_at.asc(),
    ).first()
    if job is None:
        return None
    now = datetime.utcnow()
    updated = (
        session.query(IngestionJob)
        .filter(IngestionJob.id == job.id, IngestionJob.status == "pending")
        .update(
            {"status": "running", "started_at": now, "heartbeat_at": now},
            synchronize_session=False,
        )
    )
    session.commit()
    if updated != 1:
        return None
    session.expire_all()
    return session.get(IngestionJob, job.id)


def find_active_ingestion_job(session: Session, source_id: str) -> IngestionJob | None:
    return (
        session.query(IngestionJob)
        .filter(
            IngestionJob.source_id == source_id,
            IngestionJob.status.in_(("running", "pending")),
        )
        .order_by(IngestionJob.created_at.desc())
        .first()
    )


def enqueue_ingestion_job(
    session: Session,
    *,
    source_id: str,
    job_type: str = "manual",
) -> tuple[IngestionJob | None, bool]:
    """Return (job, created). created=False when reusing an active queued/running job."""

    def _write() -> tuple[IngestionJob | None, bool]:
        recover_stale_jobs(session)
        active = find_active_ingestion_job(session, source_id)
        if active is not None:
            return active, False
        job = IngestionJob(job_type=job_type, source_id=source_id, status="pending")
        session.add(job)
        session.commit()
        session.refresh(job)
        return job, True

    return serialized_sqlite_write(_write)


def find_active_article_recrawl_job(session: Session, article_id: str) -> IngestionJob | None:
    needle = f'"article_id": "{article_id}"'
    return (
        session.query(IngestionJob)
        .filter(
            IngestionJob.job_type == "article_recrawl",
            IngestionJob.status.in_(("running", "pending")),
            IngestionJob.payload_json.contains(needle),
        )
        .order_by(IngestionJob.created_at.desc())
        .first()
    )


def enqueue_article_recrawl(
    session: Session,
    *,
    article_id: str,
    source_id: str,
) -> tuple[IngestionJob | None, bool]:
    """Return (job, created). created=False when reusing an active queued/running job."""

    def _write() -> tuple[IngestionJob | None, bool]:
        recover_stale_jobs(session)
        active = find_active_article_recrawl_job(session, article_id)
        if active is not None:
            return active, False
        job = IngestionJob(job_type="article_recrawl", source_id=source_id, status="pending")
        job.payload_json = json.dumps({"article_id": article_id, "source_id": source_id}, ensure_ascii=False)
        session.add(job)
        session.commit()
        session.refresh(job)
        return job, True

    return serialized_sqlite_write(_write)
