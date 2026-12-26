"""Metrics snapshot persistence."""
from __future__ import annotations

import json
import os
from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.orm import Session
from loguru import logger

from services.publishing.metrics.adapters.base import PostMetricsItem
from src.db.models.publishing_metrics import PublishPostMetricSnapshot
from src.utils.shadow_reads import shadow_read_scope


def metrics_query_mode() -> str:
    """Select the optimized read path, legacy fallback, or shadow comparison."""
    mode = os.getenv("AINEWS_METRICS_QUERY_MODE", "on").strip().lower()
    return mode if mode in {"off", "shadow", "on"} else "on"


def upsert_metric_snapshot(
    session: Session,
    *,
    job_id: str,
    account_id: str,
    platform: str,
    snapshot_date: date,
    metrics: PostMetricsItem,
) -> PublishPostMetricSnapshot:
    row = (
        session.query(PublishPostMetricSnapshot)
        .filter_by(job_id=job_id, snapshot_date=snapshot_date)
        .one_or_none()
    )
    if row is None:
        row = PublishPostMetricSnapshot(
            job_id=job_id,
            account_id=account_id,
            platform=platform,
            snapshot_date=snapshot_date,
        )
        session.add(row)

    row.platform_post_id = (metrics.platform_post_id or "").strip() or None
    row.view_count = metrics.view_count
    row.like_count = metrics.like_count
    row.comment_count = metrics.comment_count
    row.share_count = metrics.share_count
    row.favorite_count = metrics.favorite_count
    row.follow_count = metrics.follow_count
    row.play_3s_rate = metrics.play_3s_rate
    row.completion_rate = metrics.completion_rate
    row.avg_watch_sec = metrics.avg_watch_sec
    row.profile_click_count = metrics.profile_click_count
    row.raw_json = json.dumps(metrics.raw or {}, ensure_ascii=False)
    row.fetched_at = datetime.utcnow()
    session.flush()
    return row


def _get_latest_metrics_by_job_ids_legacy(
    session: Session,
    job_ids: list[str],
) -> dict[str, PublishPostMetricSnapshot]:
    if not job_ids:
        return {}
    latest: dict[str, PublishPostMetricSnapshot] = {}
    unique_ids = list(dict.fromkeys(job_ids))
    for start in range(0, len(unique_ids), 500):
        chunk = unique_ids[start : start + 500]
        rows = (
            session.query(PublishPostMetricSnapshot)
            .filter(PublishPostMetricSnapshot.job_id.in_(chunk))
            .order_by(
                PublishPostMetricSnapshot.job_id.asc(),
                PublishPostMetricSnapshot.snapshot_date.desc(),
                PublishPostMetricSnapshot.fetched_at.desc(),
            )
            .all()
        )
        for row in rows:
            if row.job_id not in latest:
                latest[row.job_id] = row
    return latest


def _get_latest_metrics_by_job_ids_batched(
    session: Session,
    job_ids: list[str],
) -> dict[str, PublishPostMetricSnapshot]:
    if not job_ids:
        return {}
    latest: dict[str, PublishPostMetricSnapshot] = {}
    unique_ids = list(dict.fromkeys(job_ids))
    for start in range(0, len(unique_ids), 500):
        chunk = unique_ids[start : start + 500]
        ranked = (
            session.query(
                PublishPostMetricSnapshot.id.label("snapshot_id"),
                func.row_number()
                .over(
                    partition_by=PublishPostMetricSnapshot.job_id,
                    order_by=(
                        PublishPostMetricSnapshot.snapshot_date.desc(),
                        PublishPostMetricSnapshot.fetched_at.desc(),
                        PublishPostMetricSnapshot.id.desc(),
                    ),
                )
                .label("snapshot_rank"),
            )
            .filter(PublishPostMetricSnapshot.job_id.in_(chunk))
            .subquery()
        )
        rows = (
            session.query(PublishPostMetricSnapshot)
            .join(ranked, ranked.c.snapshot_id == PublishPostMetricSnapshot.id)
            .filter(ranked.c.snapshot_rank == 1)
            .all()
        )
        latest.update({row.job_id: row for row in rows})
    return latest


def get_latest_metrics_by_job_ids(
    session: Session,
    job_ids: list[str],
) -> dict[str, PublishPostMetricSnapshot]:
    mode = metrics_query_mode()
    if mode == "off":
        return _get_latest_metrics_by_job_ids_legacy(session, job_ids)

    if mode == "shadow":
        legacy = _get_latest_metrics_by_job_ids_legacy(session, job_ids)
        try:
            with shadow_read_scope(session) as can_compare:
                if can_compare:
                    batched = _get_latest_metrics_by_job_ids_batched(session, job_ids)
                    mismatches = set(batched) != set(legacy)
                    if not mismatches:
                        mismatches = any(
                            batched[job_id].id != legacy[job_id].id
                            for job_id in legacy
                        )
                    if mismatches:
                        logger.warning("metrics snapshot shadow response mismatch")
        except Exception as exc:
            logger.warning(
                "metrics snapshot shadow candidate failed error_type={}",
                type(exc).__name__,
            )
        return legacy
    return _get_latest_metrics_by_job_ids_batched(session, job_ids)
