"""Review specific video editions, using only already synced publishing data."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from statistics import median
from typing import Literal

from sqlalchemy import func
from sqlalchemy.orm import Session, load_only

from services.premium_video.reference import effective_style
from services.publishing.metrics.post_id import is_synthetic_platform_post_id
from src.db.models.premium_video import PremiumVideoJob, VideoRecipeVersion, VideoRelease
from src.db.models.publishing import PublishJob, PublisherAccount
from src.db.models.publishing_metrics import PublishPostMetricSnapshot as Snapshot

Window = Literal["latest", "24h", "72h"]
FIELDS = ("view_count", "play_3s_rate", "completion_rate", "avg_watch_sec", "like_count", "comment_count",
          "share_count", "favorite_count", "follow_count", "profile_click_count")


def record_release(db: Session, work: PremiumVideoJob, post: PublishJob) -> None:
    try:
        pack = json.loads(work.materials_json or "{}")
    except ValueError:
        pack = {}
    pack = pack if isinstance(pack, dict) else {}
    ref = pack.get("reference") or {}
    style, target = effective_style(pack), ref.get("target_sec")
    if pack.get("remake"):
        manifest = json.loads(work.qa_json)["remake"]
        account = db.get(PublisherAccount, post.account_id)
        style = {**style, "remake": manifest, "account_id": post.account_id, "platform": account.platform}
        target = manifest["target_sec"]
    db.merge(VideoRelease(
        publish_job_id=post.id, work_id=work.id, video_path=post.video_path,
        recipe_id=ref.get("recipe_id") if ref.get("source_kind") == "recipe" else None,
        target_sec=target, style_json=json.dumps(style, ensure_ascii=False),
    ))
    db.flush()


def _utc(value: datetime | None) -> str | None:
    return value.isoformat(timespec="microseconds") + "Z" if value else None


def _snapshot_map(db: Session, posts: dict, window: Window) -> dict:
    """One observation per post. Use elapsed time, not calendar-day boundaries."""
    selected = {}
    ids = [key for key, (post, _) in posts.items()
           if post.status == "published" and post.metrics_match_status not in ("unmatched", "manual_matched")]
    delay = {"latest": 0, "24h": 24, "72h": 72}[window]
    for index in range(0, len(ids), 500):
        query = db.query(Snapshot).options(load_only(
            Snapshot.job_id, Snapshot.fetched_at, Snapshot.platform, Snapshot.account_id, Snapshot.platform_post_id,
            *(getattr(Snapshot, key) for key in FIELDS),
        )).filter(Snapshot.job_id.in_(ids[index:index+500]))
        sort = Snapshot.fetched_at.desc() if not delay else Snapshot.fetched_at.asc()
        for snap in query.order_by(sort, Snapshot.id).yield_per(250):
            if snap.job_id in selected or not snap.fetched_at:
                continue
            post, platform = posts[snap.job_id]
            if post.account_id != snap.account_id or platform != snap.platform:
                continue
            # A prior sync may refer to a different work, even after an exact re-match.
            # Historical records without an ID remain in the publishing dashboard.
            if not snap.platform_post_id or snap.platform_post_id != (post.platform_post_id or "").strip():
                continue
            if not post.published_at and delay:
                continue
            if post.published_at and snap.fetched_at < post.published_at + timedelta(hours=delay):
                continue
            values = {field: getattr(snap, field) for field in FIELDS}
            if any(value is not None for value in values.values()):
                selected[snap.job_id] = {**values, "fetched_at": _utc(snap.fetched_at)}
    return selected


def _publications(db: Session):
    return (db.query(PublishJob, PublisherAccount.platform, PublisherAccount.nickname,
                     VideoRelease, VideoRecipeVersion)
            .outerjoin(PublisherAccount, PublishJob.account_id == PublisherAccount.id)
            .outerjoin(VideoRelease, VideoRelease.publish_job_id == PublishJob.id)
            .outerjoin(VideoRecipeVersion, VideoRelease.recipe_id == VideoRecipeVersion.id)
            .options(load_only(VideoRecipeVersion.id, VideoRecipeVersion.name, VideoRecipeVersion.revision))
            .filter(PublishJob.source_type == "premium_video")
            .order_by(PublishJob.created_at.desc(), PublishJob.id))


def _item(row) -> dict:
    post, platform, nickname, release, recipe = row
    attribution = "missing"
    if release:
        attribution = "recorded" if (release.work_id == post.source_id and
                                      release.video_path == post.video_path) else "changed"
    if attribution != "recorded":
        release = recipe = None
    style = json.loads(release.style_json) if release else None
    remake = style.pop("remake", None) if style else None
    if remake and (style.pop("account_id", None) != post.account_id or style.pop("platform", None) != platform):
        attribution, release, style, remake = "changed", None, None, None
    return {
        "job_id": post.id, "work_id": post.source_id, "title": post.title, "status": post.status,
        "account_id": post.account_id, "platform": platform, "nickname": nickname,
        "published_at": _utc(post.published_at), "scheduled_at": _utc(post.scheduled_at),
        "attribution": attribution, "match": post.metrics_match_status,
        "recipe": {"id": recipe.id, "name": recipe.name, "revision": recipe.revision} if recipe else None,
        "video_style": style, **({"remake": remake} if remake else {}),
        "target_sec": release.target_sec if release else None,
    }


def _group_key(row: dict) -> tuple:
    return row["recipe"]["id"], row["account_id"], row["platform"]


def _conflicting_posts(db: Session, posts: dict) -> set[tuple]:
    """Check all editions, even if this report is for just one work or series."""
    ids = sorted({p.platform_post_id.strip() for p, _ in posts.values()
                  if p.status == "published" and p.metrics_match_status == "matched"
                  and not is_synthetic_platform_post_id(p.platform_post_id)})
    conflicts = set()
    post_id = func.trim(PublishJob.platform_post_id)
    for i in range(0, len(ids), 500):
        matches = (db.query(PublishJob.account_id, post_id)
                   .join(VideoRelease, VideoRelease.publish_job_id == PublishJob.id)
                   .filter(PublishJob.source_type == "premium_video", PublishJob.status == "published",
                           PublishJob.metrics_match_status == "matched", post_id.in_(ids[i:i+500]),
                           VideoRelease.work_id == PublishJob.source_id, VideoRelease.video_path == PublishJob.video_path)
                   .group_by(PublishJob.account_id, post_id)
                   .having(func.count(func.distinct(VideoRelease.recipe_id)) > 1))
        conflicts.update((account, key) for account, key in matches)
    return conflicts


def _groups(rows: list[dict], posts: dict, window: Window) -> list[dict]:
    buckets = {}
    for row in rows:
        if not row["recipe"] or row["status"] != "published":
            continue
        key = _group_key(row)
        if key not in buckets:
            buckets[key] = ({k: row[k] for k in ("recipe", "account_id", "platform", "nickname")}, {}, set())
        post = posts[row["job_id"]][0]
        post_key = (post.platform_post_id or "").strip()
        if row["recipe_conflict"]:
            buckets[key][2].add(post_key)
        elif row["metrics"] and row["match"] == "matched" and not is_synthetic_platform_post_id(post_key):
            samples = buckets[key][1]
            previous = samples.get(post_key)
            select = max if window == "latest" else min
            samples[post_key] = (select(previous, row["metrics"], key=lambda m: m["fetched_at"])
                                 if previous else row["metrics"])
    groups = []
    for info, observations, conflicts in buckets.values():
        counts, medians = {}, {}
        for field in FIELDS:
            values = [m[field] for m in observations.values() if m[field] is not None]
            counts[field] = len(values)
            medians[field] = median(values) if values else None
        groups.append({**info, "sample_size": len(observations), "conflicting_posts": len(conflicts),
                       "counts": counts, "medians": medians})
    return sorted(groups, key=lambda g: (-g["recipe"]["revision"], g["platform"] or "", g["account_id"]))


def review(db: Session, window: Window, *, work_id: str | None = None, series_id: str | None = None) -> dict:
    query = _publications(db)
    if work_id:
        rows = [(row, _item(row)) for row in query.filter(PublishJob.source_id == work_id)]
        keys = {_group_key(item) for _, item in rows if item["recipe"]}
        if keys:
            others = query.filter(PublishJob.source_id != work_id, PublishJob.status == "published",
                                  VideoRelease.recipe_id.in_({k[0] for k in keys}),
                                  PublishJob.account_id.in_({k[1] for k in keys}))
            rows.extend((row, item) for row in others if (item := _item(row))["recipe"] and _group_key(item) in keys)
    else:
        rows = [(row, item) for row in query.filter(VideoRecipeVersion.series_id == series_id)
                if (item := _item(row))["recipe"]]
    posts = {row[0].id: (row[0], row[1]) for row, _ in rows}
    metrics = _snapshot_map(db, posts, window)
    conflicts = _conflicting_posts(db, posts)
    items = []
    for row, item in rows:
        post = row[0]
        item["metrics"] = metrics.get(post.id)
        item["recipe_conflict"] = bool(item["recipe"] and post.status == "published" and
                                       post.metrics_match_status == "matched" and
                                       (post.account_id, (post.platform_post_id or "").strip()) in conflicts)
        items.append(item)
    return {"window": window, "groups": _groups(items, posts, window),
            "items": [row for row in items if not work_id or row["work_id"] == work_id]}
