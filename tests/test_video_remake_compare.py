"""Compare only versions of the same source, using attributable observations."""
import json
from copy import deepcopy

import pytest

from src.db.models.premium_video import VideoRelease
from src.db.models.publishing import PublishJob
from tests.test_premium_publish_task import _account
from tests.test_premium_video_review import START, metric
from tests.test_video_remake import read, source, studio
from tests.test_video_remake_production import production
from tests.test_video_remake_release import finished


@pytest.fixture
def editions(finished):
    client, factory, url = finished
    parent = json.loads(read(client, url)[0]["qa_json"])["remake"]
    with factory() as db:
        _account(db, "second", "douyin", "演示乙")
        db.commit()
        for index, key in enumerate(["a", "b", "other", "wrong-source", "changed", "manual"]):
            record = deepcopy(parent)
            account = "second" if key == "other" else "demo"
            platform = "douyin" if key == "other" else "wechat_channels"
            if key == "wrong-source":
                record["source_sha256"] = "1" * 64
            if key == "b":
                record.update(personal_style={"name": "简洁版", "revision": 2}, on_camera_ratio=.5)
                record["lines"].append({"role": "扩充", "shot_ids": [], "shots": [{"asset_id": "replacement"}]})
                record["used_assets"] = [{"id": "replacement", "name": "新版素材", "library": {"id": "private"}}]
            post = PublishJob(id=key, source_type="premium_video", account_id=account, source_id="work-" + key,
                              video_path=key + ".mp4", title="版本 " + key, status="published", published_at=START,
                              metrics_match_status="manual_matched" if key == "manual" else "matched",
                              platform_post_id="platform-" + key)
            db.add(post)
            db.add(VideoRelease(publish_job_id=key, work_id=post.source_id, video_path=post.video_path,
                                style_json=json.dumps({"remake": record, "platform": platform,
                                                       "account_id": "second" if key == "changed" else account})))
            db.commit()
            metric(db, post, 8, 23, platform=platform)
            metric(db, post, 26, index, 0 if index == 1 else None, platform=platform)
            metric(db, post, 80, 300 + index, 75.2, platform=platform)
            metric(db, post, 120, 999, platform="other")
    return client, url + "/remake/compare", factory


def test_version_review_groups_by_recorded_account_and_window_without_raw_scripts(editions):
    client, url, _ = editions
    response = client.get(url + "?window=24h")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["window"] == "24h" and len(data["local"]) == 1
    assert "source_sha256" not in response.text and "sensitive" not in response.text
    assert "video_path" not in response.text and "source_note" not in response.text and "private" not in response.text
    assert "wrong-source" not in response.text and "changed" not in response.text
    groups = {g["account_id"]: g for g in data["groups"]}
    assert set(groups) == {"second", "demo"} and len(groups["second"]["items"]) == 1
    assert groups["demo"]["platform"] == "wechat_channels"
    rows = {r["title"]: r for r in groups["demo"]["items"]}
    assert rows["版本 a"]["metrics"]["view_count"] == 0 and rows["版本 a"]["metrics"]["completion_rate"] is None
    b = rows["版本 b"]
    assert b["metrics"]["completion_rate"] == 0 and b["personal_style"]["revision"] == 2
    assert b["on_camera_ratio"] == .5 and b["expanded"] == 1 and b["replacements"] == ["新版素材"]
    assert b["roles"][-1] == "扩充" and rows["版本 manual"]["metrics"] is None
    for suffix in ("", "?window=72h"):
        groups = client.get(url + suffix).json()["groups"]
        versions = [item for g in groups for item in g["items"] if item["title"] == "版本 a"]
        assert versions[0]["metrics"]["view_count"] == 300
    assert client.get(url + "?window=1h").status_code == 422


def test_same_platform_post_cannot_supply_competing_results(editions):
    client, url, factory = editions
    with factory() as db:
        db.get(PublishJob, "b").platform_post_id = "platform-a"
        db.commit()
    group = next(g for g in client.get(url).json()["groups"] if g["account_id"] == "demo")
    assert not any(r["metrics"] for r in group["items"])
    assert all("重复" in row["note"] for row in group["items"] if row["title"] != "版本 manual")
