"""The queue owns a specific export even when the creator edits or deletes the draft."""
from pathlib import Path

import pytest

from services.premium_video import cleanup, qa
from services.premium_video.publish_task import create_publish_task
from services.publishing.path_guard import resolve_video_path
from src.db.models.publishing import PublishJob
from src.utils.paths import get_data_dir
from tests.test_premium_publish_task import _account, _job
from tests.test_premium_video_api import _client


@pytest.fixture
def studio_db(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    get_data_dir.cache_clear()
    client, factory = _client()
    with factory() as session:
        _account(session, "acc", "douyin", "主账号")
        _account(session, "alt", "douyin", "副账号")
        _account(session, "wx", "wechat_channels", "视频号")
        session.commit()
        yield client, session
    get_data_dir.cache_clear()


def queue(db, job, account="acc"):
    result = create_publish_task(db, job, {"account_id": account})
    assert result["ok"], result
    db.commit()
    return db.get(PublishJob, result["jobs"][0]["id"])


def test_rerender_and_delete_do_not_touch_queued_cuts(studio_db, monkeypatch):
    client, db = studio_db
    job = _job(db, "1"*32)
    url = "/api/premium-videos/" + job.id
    monkeypatch.setattr(qa, "render_narrated_cut", lambda props, out, **kw: out.write_bytes(props["bytes"]))
    monkeypatch.setattr(qa, "build_narrated_cut_props", lambda _: {"bytes": data})
    monkeypatch.setattr(qa, "attach_image_paths", lambda db, props: props)
    monkeypatch.setattr(qa, "assess", lambda *a, **kw: {"ok": True, "releaseReady": True})
    first = queue(db, job)
    first_path = resolve_video_path(first.video_path)
    for account, data in [("alt", b"new"), ("wx", b"third")]:
        job.video_path = ""
        job.status = "active"
        qa.apply_render(db, job)
        db.commit()
        assert client.get(url + "/video").content == data
        db.expire_all()
        task = queue(db, job, account)
        assert resolve_video_path(task.video_path).read_bytes() == data
        assert first_path.read_bytes() == b"mp4"
    assert len({p.video_path for p in db.query(PublishJob)}) == 3
    assert Path(job.video_path).read_bytes() == b"third"
    cleanup.delete_job(db, job)
    db.commit()
    assert {resolve_video_path(p.video_path).read_bytes() for p in db.query(PublishJob)} == {b"mp4", b"new", b"third"}


def test_missing_versioned_file_never_recovers_an_older_export(studio_db):
    _, db = studio_db
    job = _job(db)
    queue(db, job)
    job.video_path = str(qa.cut_file(job.id).parent / job.id / "cuts" / "1.mp4")
    assert qa.publish_cut(job) is None
