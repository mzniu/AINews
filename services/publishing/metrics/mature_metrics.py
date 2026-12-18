"""Mature D1/D3 publish metrics and pending queue stats."""
from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Iterable, Sequence

from sqlalchemy import func
from sqlalchemy.orm import Session
from loguru import logger

from services.publishing.metrics.snapshot_store import metrics_query_mode
from src.db.models.publishing import PublishJob
from src.db.models.publishing_metrics import PublishPostMetricSnapshot
from src.utils.shadow_reads import shadow_read_scope

DEFAULT_HORIZONS = (24, 72)
COUNT_METRICS = ("like", "comment", "share", "favorite", "follow")


def _empty_summary() -> dict:
    return {
        "sample_size": 0,
        "median_views": None,
        "mean_views": None,
        "hit_rate_1k": None,
        "hit_rate_10k": None,
        "completion_rate": None,
        "average_watch_seconds": None,
        "engagement_rates": {metric: None for metric in (*COUNT_METRICS, "total")},
    }


def _mean_present(rows: Sequence[PublishPostMetricSnapshot], attr: str) -> float | None:
    values = [
        float(getattr(row, attr))
        for row in rows
        if getattr(row, attr, None) is not None
    ]
    return statistics.fmean(values) if values else None


def _metric_summary(rows: Sequence[PublishPostMetricSnapshot]) -> dict:
    if not rows:
        return _empty_summary()
    views = [int(row.view_count or 0) for row in rows]
    total_views = sum(views)
    count_totals = {
        "like": sum(int(row.like_count or 0) for row in rows),
        "comment": sum(int(row.comment_count or 0) for row in rows),
        "share": sum(int(row.share_count or 0) for row in rows),
        "favorite": sum(int(row.favorite_count or 0) for row in rows),
        "follow": sum(int(row.follow_count or 0) for row in rows),
    }
    engagement_rates = {
        metric: (count_totals[metric] / total_views if total_views else None)
        for metric in COUNT_METRICS
    }
    engagement_rates["total"] = (
        sum(count_totals.values()) / total_views if total_views else None
    )
    return {
        "sample_size": len(rows),
        "median_views": statistics.median(views),
        "mean_views": statistics.fmean(views),
        "hit_rate_1k": sum(view >= 1_000 for view in views) / len(views),
        "hit_rate_10k": sum(view >= 10_000 for view in views) / len(views),
        "completion_rate": _mean_present(rows, "completion_rate"),
        "average_watch_seconds": _mean_present(rows, "avg_watch_sec"),
        "engagement_rates": engagement_rates,
    }


def _first_mature_snapshots_legacy(
    session: Session,
    *,
    platform: str,
    horizon_hours: int,
    published_after: datetime | None,
    published_before: datetime | None,
) -> list[PublishPostMetricSnapshot]:
    jobs = (
        session.query(PublishJob)
        .filter(
            PublishJob.status == "published",
            PublishJob.published_at.isnot(None),
        )
        .join(
            PublishPostMetricSnapshot,
            PublishPostMetricSnapshot.job_id == PublishJob.id,
        )
        .filter(PublishPostMetricSnapshot.platform == platform)
    )
    if published_after is not None:
        jobs = jobs.filter(PublishJob.published_at >= published_after)
    if published_before is not None:
        jobs = jobs.filter(PublishJob.published_at < published_before)

    job_ids = [job.id for job in jobs.distinct().all()]
    selected: list[PublishPostMetricSnapshot] = []
    for job_id in job_ids:
        job = session.get(PublishJob, job_id)
        if job is None or job.published_at is None:
            continue
        maturity_at = job.published_at + timedelta(hours=horizon_hours)
        row = (
            session.query(PublishPostMetricSnapshot)
            .filter(
                PublishPostMetricSnapshot.job_id == job_id,
                PublishPostMetricSnapshot.fetched_at >= maturity_at,
            )
            .order_by(
                PublishPostMetricSnapshot.fetched_at.asc(),
                PublishPostMetricSnapshot.id.asc(),
            )
            .first()
        )
        if row is not None:
            selected.append(row)
    return selected


def _get_mature_platform_metrics_legacy(
    session: Session,
    *,
    platforms: Iterable[str] | None,
    horizons: Sequence[int],
    published_after: datetime | None,
    published_before: datetime | None,
) -> dict[str, dict[str, dict]]:
    selected_platforms = list(platforms or [])
    if not selected_platforms:
        selected_platforms = [
            str(value)
            for (value,) in session.query(PublishPostMetricSnapshot.platform)
            .distinct()
            .order_by(PublishPostMetricSnapshot.platform.asc())
            .all()
            if value
        ]
    result: dict[str, dict[str, dict]] = {}
    for platform in selected_platforms:
        result[platform] = {}
        for horizon in horizons:
            rows = _first_mature_snapshots_legacy(
                session,
                platform=platform,
                horizon_hours=int(horizon),
                published_after=published_after,
                published_before=published_before,
            )
            result[platform][f"{int(horizon)}h"] = _metric_summary(rows)
    return result


def _first_mature_snapshots_by_platform(
    session: Session,
    *,
    platforms: Sequence[str],
    horizons: Sequence[int],
    published_after: datetime | None,
    published_before: datetime | None,
) -> dict[tuple[str, int], list[PublishPostMetricSnapshot]]:
    results = {
        (platform, int(horizon)): []
        for platform in platforms
        for horizon in horizons
    }
    if not results:
        return results

    eligible_jobs = (
        session.query(
            PublishPostMetricSnapshot.job_id.label("job_id"),
            PublishPostMetricSnapshot.platform.label("platform"),
        )
        .filter(PublishPostMetricSnapshot.platform.in_(platforms))
        .distinct()
        .subquery()
    )
    query = (
        session.query(
            PublishJob.id,
            PublishJob.published_at,
            eligible_jobs.c.platform,
            PublishPostMetricSnapshot,
        )
        .join(eligible_jobs, eligible_jobs.c.job_id == PublishJob.id)
        .join(PublishPostMetricSnapshot, PublishPostMetricSnapshot.job_id == PublishJob.id)
        .filter(
            PublishJob.status == "published",
            PublishJob.published_at.isnot(None),
        )
    )
    if published_after is not None:
        query = query.filter(PublishJob.published_at >= published_after)
    if published_before is not None:
        query = query.filter(PublishJob.published_at < published_before)

    selected: set[tuple[str, int, str]] = set()
    rows = query.order_by(
        PublishJob.id.asc(),
        eligible_jobs.c.platform.asc(),
        PublishPostMetricSnapshot.fetched_at.asc(),
        PublishPostMetricSnapshot.id.asc(),
    ).yield_per(500)
    for job_id, published_at, platform, snapshot in rows:
        if snapshot.fetched_at is None:
            continue
        for horizon in horizons:
            horizon_hours = int(horizon)
            key = (platform, horizon_hours, job_id)
            if key in selected:
                continue
            maturity_at = published_at + timedelta(hours=horizon_hours)
            if snapshot.fetched_at >= maturity_at:
                selected.add(key)
                results[(platform, horizon_hours)].append(snapshot)
    return results


def _get_mature_platform_metrics_batched(
    session: Session,
    *,
    platforms: Iterable[str] | None = None,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    published_after: datetime | None = None,
    published_before: datetime | None = None,
) -> dict[str, dict[str, dict]]:
    """Return first mature snapshot metrics per platform and horizon."""
    selected_platforms = list(platforms or [])
    if not selected_platforms:
        selected_platforms = [
            str(value)
            for (value,) in session.query(PublishPostMetricSnapshot.platform)
            .distinct()
            .order_by(PublishPostMetricSnapshot.platform.asc())
            .all()
            if value
        ]
    selected_platforms = list(dict.fromkeys(selected_platforms))
    metrics_by_platform = _first_mature_snapshots_by_platform(
        session,
        platforms=selected_platforms,
        horizons=[int(horizon) for horizon in horizons],
        published_after=published_after,
        published_before=published_before,
    )
    result: dict[str, dict[str, dict]] = {platform: {} for platform in selected_platforms}
    for platform in selected_platforms:
        for horizon in horizons:
            result[platform][f"{int(horizon)}h"] = _metric_summary(
                metrics_by_platform.get((platform, int(horizon)), [])
            )
    return result


def get_mature_platform_metrics(
    session: Session,
    *,
    platforms: Iterable[str] | None = None,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    published_after: datetime | None = None,
    published_before: datetime | None = None,
) -> dict[str, dict[str, dict]]:
    """Return mature metric summaries through the configured read path."""
    mode = metrics_query_mode()
    legacy_args = {
        "platforms": list(platforms) if platforms is not None else None,
        "horizons": horizons,
        "published_after": published_after,
        "published_before": published_before,
    }
    if mode == "off":
        return _get_mature_platform_metrics_legacy(session, **legacy_args)

    if mode == "shadow":
        legacy = _get_mature_platform_metrics_legacy(session, **legacy_args)
        try:
            with shadow_read_scope(session) as can_compare:
                if can_compare:
                    batched = _get_mature_platform_metrics_batched(session, **legacy_args)
                    if batched != legacy:
                        logger.warning("mature metrics shadow response mismatch")
        except Exception as exc:
            logger.warning(
                "mature metrics shadow candidate failed error_type={}",
                type(exc).__name__,
            )
        return legacy
    return _get_mature_platform_metrics_batched(session, **legacy_args)


def get_pending_queue_stats(
    session: Session,
    *,
    now: datetime | None = None,
) -> dict:
    """Summarize pending publish jobs and oldest queue age in days."""
    current = now or datetime.utcnow()
    job_count = (
        session.query(func.count(PublishJob.id))
        .filter(PublishJob.status == "pending")
        .scalar()
        or 0
    )
    unique_video_count = (
        session.query(func.count(func.distinct(PublishJob.video_path)))
        .filter(PublishJob.status == "pending")
        .scalar()
        or 0
    )
    oldest_expr = func.min(func.coalesce(PublishJob.scheduled_at, PublishJob.created_at))
    oldest_at = (
        session.query(oldest_expr)
        .filter(PublishJob.status == "pending")
        .scalar()
    )
    oldest_age_days = None
    if oldest_at is not None:
        oldest_age_days = max(0.0, (current - oldest_at).total_seconds() / 86_400)
    return {
        "job_count": int(job_count),
        "unique_video_count": int(unique_video_count),
        "oldest_at": oldest_at.isoformat() if oldest_at is not None else None,
        "oldest_age_days": oldest_age_days,
        "estimated_days": oldest_age_days,
    }
