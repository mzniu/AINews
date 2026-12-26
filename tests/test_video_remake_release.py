"""The disposable queue never uses a live account, browser, or publishing adapter."""
import hashlib
import json
from pathlib import Path

import pytest

from services.premium_video import publish_task
from services.publishing import path_guard
from src.db.models.premium_video import PremiumVideoJob, PresenterProfile, VideoRelease
from src.db.models.publishing import PublishJob, PublisherAccount
from tests.test_premium_publish_task import _account
from tests.test_video_remake import read, source, studio
from tests.test_video_remake_edit import edit, save
from tests.test_video_remake_production import production, run


@pytest.fixture
def finished(production, tmp_path, monkeypatch):
    client, factory, url, _ = production
    monkeypatch.setattr(path_guard, "get_data_dir", lambda: tmp_path)
    with factory() as db:
        _account(db, "demo", "wechat_channels", "演示账号")
        _account(db, "blocked", "douyin", "未登录")
        db.flush()
        db.get(PublisherAccount, "blocked").status = "expired"
        db.commit()
    data = edit(client, url)
    data["lines"][1]["shots"][0]["presenter"] = "hidden"
    save(client, url, data)
    run(client, url, "preview")
    run(client, url, "export", preview_id=read(client, url)[0]["remake"]["preview_id"])
    return client, factory, url


def post(work):
    return {"version": work["remake"]["version"], "account_id": "demo", "title": "演示一下",
            "description": "来看看操作步骤", "tags": "教程,发布演示",
            "confirm": True, "cut_digest": hashlib.sha256(b"render").hexdigest()}


def test_account_and_cut_confirmation_prevent_unintended_requeue(finished):
    client, factory, url = finished
    work = read(client, url)[0]
    manifest = json.loads(work["qa_json"])["remake"]
    assert manifest["cut_digest"] == post(work)["cut_digest"]
    assert manifest["direct_use"] == {"audio": 0, "image": 0, "video": 0, "script": 0}
    assert manifest["on_camera_ratio"] == pytest.approx(.75, abs=.01)
    assert sum(s["frames"] for p in manifest["lines"] for s in p["shots"]) == 25*24
    listing = client.get(url + "/remake/accounts").json()
    assert [row["id"] for row in listing["accounts"]] == ["demo"] and "session" not in str(listing)
    with factory() as db:
        job = db.get(PremiumVideoJob, work["id"])
        assert not publish_task.create_publish_task(db, job, {"account_id": "demo"})["ok"]
    for bad in ({"confirm": False}, {"version": 2}, {"account_id": ""}, {"account_id": "blocked"},
                {"cut_digest": "0" * 64}, {"title": ""}, {"title": "保证赚"}):
        assert client.post(url + "/remake/publish", json={**post(work), **bad}).status_code in {409, 422}
    result = client.post(url + "/remake/publish", json=post(work))
    assert result.status_code == 200, result.text
    assert client.post(url + "/remake/publish", json={**post(work), "title": "偷偷替换"}).status_code == 409
    with factory() as db:
        task = db.query(PublishJob).one()
        assert task.status == "pending" and task.title == "演示一下" and "AI 生成内容" in task.description
        release = db.query(VideoRelease).one()
        assert release.target_sec == 25 and json.loads(release.style_json)["remake"] == manifest
    item = client.get(url + "/review").json()["items"][0]
    assert item["remake"]["cut_digest"] == manifest["cut_digest"] and item["metrics"] is None
    assert item["video_style"] == manifest["style"]
    client.delete(url).raise_for_status()
    assert Path(work["video_path"]).read_bytes() == b"render"


def test_recheck_qa_rights_and_actual_file_before_enqueue(finished):
    client, factory, url = finished
    work = read(client, url)[0]
    with factory() as db:
        job = db.get(PremiumVideoJob, work["id"])
        for key, bad in [("status", "qa_failed"), ("qa_json", "{}"), ("materials_json", json.dumps({
                **json.loads(work["materials_json"]), "remake_version": 4}))]:
            setattr(job, key, bad)
            assert not publish_task.create_publish_task(db, job, post(work))["ok"]
            db.rollback()
        db.get(PresenterProfile, "host").likeness_authorized = False
        assert not publish_task.create_publish_task(db, job, post(work))["ok"]
        db.rollback()
        Path(work["video_path"]).write_bytes(b"changed")
        assert not publish_task.create_publish_task(db, job, post(work))["ok"]
        assert not db.query(PublishJob).count()


def test_worker_rechecks_queued_cut_before_any_adapter_call(finished, monkeypatch):
    from services.publishing import orchestrator

    client, factory, url = finished
    work = read(client, url)[0]
    task = client.post(url + "/remake/publish", json=post(work))
    task.raise_for_status()
    key = task.json()["jobs"][0]["id"]
    monkeypatch.setattr(orchestrator, "get_adapter", lambda *_: pytest.fail("must stop before choosing adapter"))
    Path(work["video_path"]).write_bytes(b"changed after queueing")
    orchestrator.PublishOrchestrator(factory).publish_job(key)
    with factory() as db:
        row = db.get(PublishJob, key)
        assert row.status == "failed" and "成片" in row.error_message
