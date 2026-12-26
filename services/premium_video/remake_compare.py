"""Side by side summaries of cuts from the same source. Never report inferred metrics."""
from __future__ import annotations

from sqlalchemy import func

from services.premium_video import video_review
from services.premium_video.jobs import _load_json
from services.publishing.metrics.post_id import is_synthetic_platform_post_id
from src.db.models.premium_video import PremiumVideoJob, VideoRelease
from src.db.models.publishing import PublishJob


def _summary(manifest):
    personal = manifest.get("personal_style")
    writing = manifest.get("writing", {})
    lines = manifest["lines"]
    return {
        "version": manifest["version"], "source_revision": manifest["source_revision"],
        "duration_sec": manifest["duration_sec"], "target_sec": manifest["target_sec"],
        "roles": [line["role"] for line in lines],
        "expanded": sum(not line["shot_ids"] for line in lines),
        "skipped": len(manifest["skipped_shot_ids"]),
        "style": manifest["style"], "personal_style": (
            {"name": personal["name"], "revision": personal["revision"]} if personal else None),
        "has_playbook": bool(writing.get("playbook_id")), "has_preference": bool(writing.get("preference")),
        "on_camera_ratio": manifest["on_camera_ratio"], "direct_use": manifest["direct_use"],
        "replacements": [a["name"] for a in manifest["used_assets"] if not a.get("origin")],
        "gallery_count": len(manifest["images"]),
    }


def _duplicates(db, posts):
    """A single external post can't be credited to two video releases, even across sources."""
    ids = sorted({post.platform_post_id.strip() for post, _ in posts.values()
                  if not is_synthetic_platform_post_id(post.platform_post_id)})
    key = func.trim(PublishJob.platform_post_id)
    collisions = set()
    for start in range(0, len(ids), 500):
        rows = (db.query(PublishJob.account_id, key)
                .filter(PublishJob.status == "published", PublishJob.source_type == "premium_video",
                        PublishJob.metrics_match_status == "matched", key.in_(ids[start:start+500]))
                .group_by(PublishJob.account_id, key).having(func.count(PublishJob.id) > 1))
        collisions.update((account, post_id) for account, post_id in rows)
    return collisions


def compare(db, job, window: video_review.Window):
    source = _load_json(job.materials_json)["remake"]["sha256"]
    results = {"window": window, "local": [], "groups": []}
    # The text search only reduces the number of JSON objects read. Always compare the full digest.
    query = (db.query(PremiumVideoJob.id, PremiumVideoJob.plan_json, PremiumVideoJob.qa_json)
             .filter(PremiumVideoJob.status == "ready", PremiumVideoJob.qa_json.contains(source))
             .order_by(PremiumVideoJob.updated_at.desc()))
    for key, plan, qa in query.yield_per(50):
        manifest = _load_json(qa).get("remake")
        if manifest and manifest.get("source_sha256") == source:
            results["local"].append({"title": _load_json(plan).get("title", ""), "work_id": key,
                                     "metrics": None, **_summary(manifest)})
    query = video_review._publications(db).filter(VideoRelease.style_json.contains(source),
                                                 PublishJob.status == "published")
    posts, summaries, groups = {}, {}, {}
    for row in query.yield_per(50):
        item = video_review._item(row)
        manifest = item.get("remake")
        if not manifest or manifest.get("source_sha256") != source:
            continue
        key = item["job_id"]
        posts[key] = row[0], row[1]
        group = groups.setdefault((item["account_id"], item["platform"]),
                                  {**{k: item[k] for k in ("account_id", "platform", "nickname")}, "items": []})
        summaries[key] = {"title": item["title"], "published_at": item["published_at"], "work_id": item["work_id"],
                          **_summary(manifest), "metrics": None, "note": ""}
        group["items"].append(summaries[key])
    duplicates = _duplicates(db, posts)
    metrics = video_review._snapshot_map(db, posts, window)
    for key, (post, _) in posts.items():
        entry = summaries[key]
        if post.metrics_match_status != "matched" or is_synthetic_platform_post_id(post.platform_post_id):
            entry["note"] = "尚未精确匹配平台作品"
        elif (post.account_id, post.platform_post_id.strip()) in duplicates:
            entry["note"] = "平台作品重复关联，暂不计入"
        elif key not in metrics:
            entry["note"] = "所选时段还没有同步数据"
        else:
            entry["metrics"] = metrics[key]
    results["groups"] = list(groups.values())
    return results
