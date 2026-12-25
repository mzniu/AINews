"""List and inspect ingestion crawl jobs."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from src.db.models.ingestion import IngestionJob, IngestionSource

_PAYLOAD_LIMIT = 4000


def _parse_payload(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _excerpt(payload: dict[str, Any]) -> str:
    result = payload.get("result")
    if isinstance(result, dict):
        seen = result.get("seen")
        new = result.get("new")
        failed = result.get("failed")
        bits = []
        if seen is not None:
            bits.append(f"看到 {seen}")
        if new is not None:
            bits.append(f"新增 {new}")
        if failed:
            bits.append(f"失败 {failed}")
        if bits:
            return " · ".join(bits)
    title = str(payload.get("title") or "").strip()
    if title:
        return title[:120]
    url = str(payload.get("url") or "").strip()
    if url:
        return url[:120]
    return ""


def _source_names(session: Session, source_ids: set[str]) -> dict[str, str]:
    if not source_ids:
        return {}
    rows = session.query(IngestionSource).filter(IngestionSource.id.in_(source_ids)).all()
    return {row.id: row.display_name for row in rows}


def crawl_job_summary(job: IngestionJob, source_name: str | None) -> dict[str, Any]:
    payload = _parse_payload(job.payload_json)
    return {
        "id": job.id,
        "job_type": job.job_type,
        "source_id": job.source_id,
        "source_name": source_name,
        "status": job.status,
        "excerpt": _excerpt(payload),
        "created_at": job.created_at,
        "started_at": job.started_at,
        "heartbeat_at": job.heartbeat_at,
        "finished_at": job.finished_at,
        "error_message": job.error_message,
    }


def _status_counts(session: Session) -> tuple[int, int]:
    rows = (
        session.query(IngestionJob.status, func.count(IngestionJob.id))
        .filter(IngestionJob.status.in_(("pending", "running")))
        .group_by(IngestionJob.status)
        .all()
    )
    counts = dict(rows)
    return int(counts.get("pending", 0)), int(counts.get("running", 0))


def list_crawl_jobs(
    session: Session,
    *,
    status: str | None = None,
    source_id: str | None = None,
    job_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    limit = min(max(1, int(limit)), 200)
    offset = max(0, int(offset))
    query = session.query(IngestionJob)
    if status:
        query = query.filter(IngestionJob.status == status.strip().lower())
    if source_id:
        query = query.filter(IngestionJob.source_id == source_id.strip())
    if job_type:
        query = query.filter(IngestionJob.job_type == job_type.strip())
    total = query.count()
    status_rank = case(
        (IngestionJob.status == "running", 0),
        (IngestionJob.status == "pending", 1),
        else_=2,
    )
    rows = (
        query.order_by(status_rank, IngestionJob.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    names = _source_names(session, {row.source_id for row in rows})
    pending_count, running_count = _status_counts(session)
    return {
        "total": total,
        "pending_count": pending_count,
        "running_count": running_count,
        "items": [crawl_job_summary(row, names.get(row.source_id)) for row in rows],
    }


def get_crawl_job_detail(session: Session, job_id: str) -> dict[str, Any] | None:
    job = session.get(IngestionJob, job_id)
    if job is None:
        return None
    from services.ingestion.crawl_progress import read_crawl_progress

    source = session.get(IngestionSource, job.source_id)
    payload = _parse_payload(job.payload_json)
    result = payload.get("result") if isinstance(payload.get("result"), dict) else None
    text = json.dumps(payload, ensure_ascii=False, indent=2) if payload else ""
    truncated = len(text) > _PAYLOAD_LIMIT
    if truncated:
        text = text[:_PAYLOAD_LIMIT] + "\n…(已截断)"
    return {
        **crawl_job_summary(job, source.display_name if source else None),
        "title": str(payload.get("title") or "") or None,
        "url": str(payload.get("url") or "") or None,
        "result": result,
        "payload_text": text,
        "payload_truncated": truncated,
        "progress_log": read_crawl_progress(job.id),
    }
