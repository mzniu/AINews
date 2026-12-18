"""List and inspect media generation (出片) jobs."""
from __future__ import annotations

import json
import re
from collections import deque
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session, load_only

from services.ingestion.media_paths import restore_generated_media_paths
from src.db.models.ingestion import IngestedArticle, MediaGenerationJob
from src.utils.beijing_time import as_beijing_wallclock
from src.utils.paths import get_data_dir

_SAFE_LOG_NAME = re.compile(r"^[A-Za-z0-9._-]+\.log$")


def _parse_payload(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _pipeline_result(payload: dict[str, Any]) -> dict[str, Any] | None:
    if payload.get("steps") is not None or payload.get("errors") is not None:
        return payload
    return None


def media_job_summary_row(
    job: MediaGenerationJob,
    article: IngestedArticle | None,
) -> dict[str, Any]:
    payload = _parse_payload(job.payload_json)
    result = _pipeline_result(payload)
    return {
        "id": job.id,
        "article_id": job.article_id,
        "article_title": article.title if article else None,
        "status": job.status,
        "trigger_reason": job.trigger_reason,
        "created_at": as_beijing_wallclock(job.created_at),
        "started_at": as_beijing_wallclock(job.started_at),
        "finished_at": as_beijing_wallclock(job.finished_at),
        "error_message": job.error_message,
        "success": bool(result.get("success")) if result else None,
        "video_rendered": bool(result.get("video_rendered")) if result else None,
        "render_template_id": (result or payload).get("render_template_id"),
        "layout_kind": (result or payload).get("layout_kind"),
    }


def list_media_jobs(
    session: Session,
    *,
    status: str | None = None,
    article_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    limit = min(max(1, int(limit)), 200)
    offset = max(0, int(offset))
    query = session.query(MediaGenerationJob)
    if status:
        query = query.filter(MediaGenerationJob.status == status.strip().lower())
    if article_id:
        query = query.filter(MediaGenerationJob.article_id == article_id.strip())
    total = query.count()
    rows = (
        query.order_by(MediaGenerationJob.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    article_ids = {row.article_id for row in rows}
    articles = {}
    if article_ids:
        for art in (
            session.query(IngestedArticle)
            .options(load_only(IngestedArticle.id, IngestedArticle.title, raiseload=True))
            .filter(IngestedArticle.id.in_(article_ids))
        ):
            articles[art.id] = art
    status_rows = (
        session.query(MediaGenerationJob.status, func.count(MediaGenerationJob.id))
        .filter(MediaGenerationJob.status.in_(("pending", "running")))
        .group_by(MediaGenerationJob.status)
        .all()
    )
    status_counts = dict(status_rows)
    pending_count = int(status_counts.get("pending", 0))
    running_count = int(status_counts.get("running", 0))
    return {
        "total": total,
        "active_count": pending_count + running_count,
        "pending_count": pending_count,
        "running_count": running_count,
        "items": [media_job_summary_row(row, articles.get(row.article_id)) for row in rows],
    }


def get_media_job_detail(session: Session, job_id: str) -> dict[str, Any] | None:
    job = session.get(MediaGenerationJob, job_id)
    if job is None:
        return None
    article = session.get(IngestedArticle, job.article_id)
    payload = _parse_payload(job.payload_json)
    result = _pipeline_result(payload)
    video_prep_status = None
    if article:
        restore_generated_media_paths(article)
        if article.video_prep_status_json:
            try:
                video_prep_status = json.loads(article.video_prep_status_json)
            except json.JSONDecodeError:
                video_prep_status = None
    return {
        **media_job_summary_row(job, article),
        "enqueue_payload": payload if result is None else None,
        "pipeline_result": result,
        "article": {
            "id": article.id if article else job.article_id,
            "title": article.title if article else None,
            "media_pipeline_status": article.media_pipeline_status if article else None,
            "generated_video_path": article.generated_video_path if article else None,
            "score_grade": article.score_grade if article else None,
            "score_total": article.score_total if article else None,
        }
        if article
        else {"id": job.article_id},
        "video_prep_status": video_prep_status,
    }


def tail_logs_for_media_job(
    *,
    job_id: str,
    article_id: str,
    lines: int = 400,
    log_name: str | None = None,
) -> dict[str, Any]:
    """Return log lines mentioning the job or article (best-effort)."""
    line_cap = min(max(50, int(lines)), 1500)
    log_dir = get_data_dir() / "logs"
    if not log_dir.is_dir():
        return {"text": "", "truncated": False, "path": None, "matched_lines": 0}

    if log_name:
        if not _SAFE_LOG_NAME.match(log_name):
            return {"text": "", "truncated": False, "path": None, "matched_lines": 0, "error": "invalid log name"}
        path = log_dir / log_name
        if not path.is_file():
            return {"text": "", "truncated": False, "path": None, "matched_lines": 0}
        paths = [path]
    else:
        paths = sorted(
            [p for p in log_dir.iterdir() if p.is_file() and p.suffix == ".log"],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:3]

    needles = [job_id, article_id]
    matched: deque[str] = deque(maxlen=line_cap)
    total_matches = 0
    for path in paths:
        file_matches: deque[str] = deque(maxlen=line_cap)
        file_match_count = 0
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for raw_line in handle:
                    for line in raw_line.splitlines():
                        if any(n in line for n in needles if n):
                            file_match_count += 1
                            file_matches.append(line)
        except OSError:
            continue

        matched.extend(file_matches)
        total_matches += file_match_count
        if total_matches >= line_cap:
            break

    matched_lines = list(matched)
    truncated = total_matches > line_cap
    return {
        "text": "\n".join(matched_lines),
        "truncated": truncated,
        "path": str(paths[0]) if paths else None,
        "matched_lines": len(matched_lines),
        "log_files_scanned": [p.name for p in paths],
    }
