"""Recover publishing jobs and QR sessions stuck in active states."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from services.publishing.registry import load_publishing_yaml
from src.db.models.publishing import CommentReplyRun, PublishJob, QrLoginSession

ACTIVE_QR_STATUSES = ("pending", "processing", "waiting_scan", "scanned")


def load_stale_job_minutes(config_data: dict | None = None) -> int:
    data = config_data if config_data is not None else load_publishing_yaml()
    defaults = data.get("defaults") or {}
    configured = int(defaults.get("stale_job_minutes", 15))
    try:
        upload_sec = int(defaults.get("upload_timeout_sec", 600))
    except (TypeError, ValueError):
        upload_sec = 600
    # Must exceed upload_timeout_sec + form/publish steps (Kuaishou often runs 20+ min).
    floor_minutes = max(15, (upload_sec // 60) + 15)
    return max(configured, floor_minutes)


def load_publish_lock_timeout_sec() -> float:
    defaults = load_publishing_yaml().get("defaults") or {}
    upload = int(defaults.get("upload_timeout_sec", 600))
    return float(upload + 180)


def load_qr_lock_timeout_sec() -> float:
    """Shorter lock wait for QR login so users are not blocked behind publish jobs."""
    defaults = load_publishing_yaml().get("defaults") or {}
    return float(defaults.get("qr_lock_timeout_sec", 90))


def has_pending_qr_login(session: Session) -> bool:
    """True when a QR login session is waiting for the worker."""
    return (
        session.query(QrLoginSession)
        .filter_by(status="pending")
        .count()
        > 0
    )


def has_active_publish_job(session: Session) -> bool:
    """True when any job is currently uploading (enforce serial publish)."""
    return (
        session.query(PublishJob)
        .filter_by(status="uploading")
        .count()
        > 0
    )


def has_publish_job_due_within(session: Session, *, minutes: int = 20) -> bool:
    """Return whether a pending job is due now or inside the priority window."""
    due_before = datetime.utcnow() + timedelta(minutes=minutes)
    return (
        session.query(PublishJob.id)
        .filter_by(status="pending")
        .filter(
            or_(
                PublishJob.scheduled_at.is_(None),
                PublishJob.scheduled_at <= due_before,
            )
        )
        .first()
        is not None
    )


def recover_interrupted_publish_jobs(session: Session) -> int:
    """Worker startup: prior process died mid-upload; re-queue instead of blocking the serial queue."""
    updated = 0
    for job in session.query(PublishJob).filter_by(status="uploading").all():
        job.status = "pending"
        job.started_at = None
        job.finished_at = None
        updated += 1
    if updated:
        session.commit()
    return updated


def recover_stale_comment_reply_runs(
    session: Session,
    *,
    stale_minutes: int = 60,
) -> int:
    """Mark comment scans left running by a stopped worker as interrupted."""
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=stale_minutes)
    runs = (
        session.query(CommentReplyRun)
        .filter(CommentReplyRun.status == "running")
        .filter(
            (CommentReplyRun.started_at.is_(None))
            | (CommentReplyRun.started_at <= cutoff)
        )
        .all()
    )
    for run in runs:
        run.status = "failed"
        run.finished_at = now
        run.error_summary = run.error_summary or "评论扫描在工作进程重启前未完成"
    if runs:
        session.commit()
    return len(runs)


def recover_stale_publish_jobs(
    session: Session,
    *,
    stale_minutes: int | None = None,
    config_data: dict | None = None,
) -> int:
    now = datetime.utcnow()
    threshold = (
        stale_minutes
        if stale_minutes is not None
        else load_stale_job_minutes(config_data)
    )
    cutoff = now - timedelta(minutes=threshold)
    updated = 0
    for job in session.query(PublishJob).filter_by(status="uploading").all():
        anchor = job.started_at or job.created_at
        if anchor and anchor < cutoff:
            job.status = "failed"
            job.finished_at = now
            job.error_message = job.error_message or "任务中断或超时（可点击重试）"
            updated += 1
    if updated:
        session.commit()
    return updated


def recover_stale_qr_sessions(session: Session, *, stale_minutes: int = 5) -> int:
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=stale_minutes)
    updated = 0
    for row in session.query(QrLoginSession).filter(QrLoginSession.status.in_(ACTIVE_QR_STATUSES)):
        anchor = row.started_at or row.created_at
        if anchor and anchor < cutoff:
            row.status = "expired"
            row.finished_at = now
            row.error_message = row.error_message or "扫码会话超时"
            updated += 1
    if updated:
        session.commit()
    return updated
