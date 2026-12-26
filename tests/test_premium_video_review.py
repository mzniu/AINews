"""Only comparable publications are included in video recipe results."""
import json
from datetime import datetime, timedelta

from services.premium_video.video_recipes import RecipeChoice, resolve_reference
from src.db.models.publishing import PublishJob
from src.db.models.publishing_metrics import PublishPostMetricSnapshot as Metric
from tests.test_premium_publish_cuts import queue, studio_db
from tests.test_premium_publish_task import _job
from tests.test_premium_video_recipes import BASE, LIB, SPEC, STYLE, create, source

START = datetime(2025, 1, 1, 3)


def release(db, recipe, key, account="acc", post_id=None):
    job = _job(db, key * 32)
    ref = resolve_reference(db, RecipeChoice(recipe_id=recipe["id"], target_sec=65))
    job.materials_json = json.dumps({"reference": ref})
    post = queue(db, job, account)
    post.status = "published"
    post.published_at = START
    post.metrics_match_status = "matched"
    post.platform_post_id = post_id or "post-" + key
    db.commit()
    return job, post


def metric(db, post, hours, views, rate=None, platform="douyin", account=None):
    fetched = START + timedelta(hours=hours)
    db.add(Metric(job_id=post.id, account_id=account or post.account_id, platform=platform,
                  platform_post_id=post.platform_post_id,
                  fetched_at=fetched, snapshot_date=fetched.date(), view_count=views, like_count=0,
                  completion_rate=rate, play_3s_rate=31.2, raw_json='{"private":"sensitive"}'))
    db.commit()


def test_pending_replaced_only_on_explicit_requeue_then_pinned_after_publish(studio_db, source):
    client, db = studio_db
    first = create(client)
    job = _job(db, "a"*32)
    url = f"{BASE}/{job.id}/review"
    assert client.get(url).json()["items"] == []
    pending = queue(db, job)
    pending.playbook_version_id = "copy"
    pending.copy_draft_id = "draft"
    pending.playbook_attribution = "confirmed"
    job.materials_json = json.dumps({"reference": resolve_reference(db, RecipeChoice(recipe_id=first["id"]))})
    db.commit()
    assert not client.get(url).json()["items"][0]["recipe"]
    assert queue(db, job).id == pending.id
    assert pending.playbook_version_id == "copy" and pending.copy_draft_id == "draft"
    assert pending.playbook_attribution == "confirmed"
    pending.status = "published"
    pending.published_at = START
    job.materials_json = "{}"
    db.commit()
    assert client.delete(f"{LIB}/{first['id']}").status_code == 200
    item = client.get(url).json()["items"][0]
    assert item["recipe"]["id"] == first["id"] and item["recipe"]["revision"] == 1
    assert item["target_sec"] == 45 and item["video_style"] == STYLE
    assert item["published_at"].endswith("Z") and item["metrics"] is None
    assert client.get(f"{LIB}/{first['id']}/review").json()["groups"][0]["sample_size"] == 0


def test_distinct_post_metrics_by_edition_and_account_with_maturity_windows(studio_db, source):
    client, db = studio_db
    first = create(client)
    work, post = release(db, first, "a")
    metric(db, post, 12, 0)
    url = f"{BASE}/{work.id}/review"
    assert client.get(url + "?window=24h").json()["items"][0]["metrics"] is None
    metric(db, post, 24, 12, 0)
    metric(db, post, 49, 123, 34.5)
    metric(db, post, 75, 234, 56)
    metric(db, post, 100, 345, 62.3)
    metric(db, post, 122, 999, 99, account="alt")
    metric(db, post, 146, 888, 99, platform="wechat_channels")
    assert client.get(url + "?window=72h").json()["items"][0]["metrics"]["view_count"] == 234
    latest = client.get(url).json()["items"][0]
    assert latest["metrics"]["view_count"] == 345 and latest["metrics"]["completion_rate"] == 62.3
    assert latest["metrics"]["like_count"] == 0 and latest["metrics"]["comment_count"] is None
    assert "sensitive" not in str(latest) and "video_path" not in latest
    assert latest["target_sec"] == 65
    # A second copy of a platform post, another post missing one rate, and another account.
    for key, account, views, pid in [("b", "acc", 12, post.platform_post_id), ("c", "acc", 40, None),
                                     ("d", "alt", 220, None), ("e", "wx", 190, None)]:
        _, other = release(db, first, key, account, pid)
        metric(db, other, 26, views, platform="wechat_channels" if key == "e" else "douyin")
    second = client.put(LIB + "/" + first["id"], json=SPEC).json()
    _, new = release(db, second, "f")
    metric(db, new, 26, 2000, 87.5)
    stats = client.get(f"{LIB}/{second['id']}/review?window=24h").json()
    groups = {(g["recipe"]["revision"], g["account_id"]): g for g in stats["groups"]}
    assert len(groups) == 4
    assert groups[(2, "acc")]["medians"]["view_count"] == 2000
    assert groups[(1, "alt")]["medians"]["view_count"] == 220
    assert groups[(1, "wx")]["medians"]["view_count"] == 190
    group = groups[(1, "acc")]
    assert group["sample_size"] == 2 and group["medians"]["view_count"] == 26
    assert group["medians"]["completion_rate"] == 0 and group["counts"]["completion_rate"] == 1
    assert group["counts"]["comment_count"] == 0 and group["medians"]["comment_count"] is None
    assert client.get(url + "?window=24h").json()["groups"] == [group]
    assert client.get(url + "?window=3m").status_code == 422


def test_old_tasks_changed_exports_and_unmatched_data_not_misattributed(studio_db, source):
    client, db = studio_db
    first = create(client)
    work, post = release(db, first, "e")
    metric(db, post, 44, 600)
    url = f"{BASE}/{work.id}/review"
    for status in ["fuzzy_matched", "unmatched", "manual_matched"]:
        post.metrics_match_status = status
        db.commit()
        result = client.get(url).json()
        assert result["groups"][0]["sample_size"] == 0
        assert bool(result["items"][0]["metrics"]) == (status == "fuzzy_matched")
    post.metrics_match_status = "matched"
    post.video_path = "data/videos/replaced.mp4"
    db.add(PublishJob(source_type="premium_video", source_id=work.id, account_id="alt",
                      status="published", title="旧任务", video_path="another.mp4"))
    db.commit()
    result = client.get(url).json()
    assert len(result["items"]) == 2 and not result["groups"]
    assert {i["attribution"] for i in result["items"]} == {"missing", "changed"}
    assert not client.get(f"{LIB}/{first['id']}/review").json()["items"]
    assert client.get(f"{LIB}/unknown/review").status_code == 404
    assert client.get(f"{BASE}/unknown/review").status_code == 404


def test_review_ignores_snapshots_of_a_previously_bound_post_and_empty_syncs(studio_db, source):
    from services.publishing.metrics.adapters.base import PostMetricsItem
    from services.publishing.metrics.query import bind_published_post
    from services.publishing.metrics.snapshot_store import upsert_metric_snapshot

    client, db = studio_db
    recipe = create(client)
    work, post = release(db, recipe, "a")
    url = f"{BASE}/{work.id}/review"

    def sync(hours, views):
        fetched = START + timedelta(hours=hours)
        entry = upsert_metric_snapshot(db, job_id=post.id, account_id=post.account_id,
                                       platform="douyin", snapshot_date=fetched.date(),
                                       metrics=PostMetricsItem(platform_post_id=post.platform_post_id,
                                                               view_count=views))
        entry.fetched_at = fetched
        post.metrics_match_status = "matched"
        db.commit()

    sync(26, 23456)
    # An upgrade cannot recover what a historical record was bound to.
    db.query(Metric).one().platform_post_id = None
    db.commit()
    assert client.get(url).json()["items"][0]["metrics"] is None
    sync(26, 23456)
    assert client.get(url).json()["items"][0]["metrics"]["view_count"] == 23456
    bind_published_post(db, job_id=post.id, platform_post_id="correct-post")
    db.commit()
    assert client.get(url).json()["items"][0]["metrics"] is None
    sync(52, None)
    assert client.get(url).json()["groups"][0]["sample_size"] == 0
    sync(98, 0)
    sync(122, None)
    for window in ("latest", "24h", "72h"):
        data = client.get(url + "?window=" + window).json()
        assert data["groups"][0]["sample_size"] == 1
        assert data["items"][0]["metrics"]["view_count"] == 0
        assert "correct-post" not in str(data)


def test_recipe_conflicts_do_not_count_twice_even_from_single_work_or_other_series(studio_db, source):
    client, db = studio_db
    first = create(client)
    work, post = release(db, first, "a")
    metric(db, post, 24, 10)
    _, same = release(db, first, "b", post_id=post.platform_post_id)
    metric(db, same, 24 + .0001, 11)
    _, alternate = release(db, first, "c", account="alt", post_id=post.platform_post_id)
    metric(db, alternate, 24, 80)
    work_url = f"{BASE}/{work.id}/review"
    assert client.get(work_url).json()["groups"][0]["medians"]["view_count"] == 11
    assert client.get(work_url + "?window=24h").json()["groups"][0]["medians"]["view_count"] == 10
    second = client.put(LIB + "/" + first["id"], json=SPEC).json()
    _, disputed = release(db, second, "d", post_id=post.platform_post_id)
    metric(db, disputed, 26, 550)
    another = create(client, name="另一种方法")
    related, also = release(db, another, "e", post_id=post.platform_post_id)
    metric(db, also, 48, 500)
    for url in (work_url, f"{BASE}/{related.id}/review", f"{LIB}/{second['id']}/review",
                f"{LIB}/{another['id']}/review"):
        result = client.get(url).json()
        for row in result["items"]:
            assert row["recipe_conflict"] == (row["account_id"] == "acc")
            assert row["metrics"]
        for group in result["groups"]:
            if group["account_id"] == "acc":
                assert group["sample_size"] == 0 and group["conflicting_posts"] == 1
            else:
                assert group["sample_size"] == 1 and group["medians"]["view_count"] == 80
    disputed.metrics_match_status = "fuzzy_matched"
    also.video_path = "data/another.mp4"
    db.commit()
    assert client.get(work_url).json()["groups"][0]["sample_size"] == 1
