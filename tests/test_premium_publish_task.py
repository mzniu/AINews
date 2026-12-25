"""Premium films can be placed on the publish queue, including a Beijing schedule."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.db.models.premium_video import PremiumVideoJob
from src.db.models.publishing import PublishJob, PublisherAccount


def _session(tmp_path, monkeypatch):
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{(tmp_path / 'publish.db').as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    from src.db.engine import get_session_factory, init_db

    init_db()
    return get_session_factory()()


def _account(session, account_id, platform, nickname):
    session.add(PublisherAccount(
        id=account_id,
        platform=platform,
        nickname=nickname,
        platform_uid=account_id,
        session_path=f"data/publish/sessions/{account_id}.enc",
        status="active",
    ))


def _job(session, job_id="job1", *, with_video=True):
    from services.premium_video.qa import cut_file

    job = PremiumVideoJob(
        id=job_id,
        entry_article_id="0" * 32,
        stage="render",
        status="ready",
        plan_json='{"title":"片头标题"}',
        materials_json="{}",
        timeline_json="{}",
        video_path="",
        qa_json="{}",
        error="",
        mode="execute",
    )
    if with_video:
        video = cut_file(job_id)
        video.write_bytes(b"mp4")
        job.video_path = str(video)
    session.add(job)
    session.commit()
    return job


def test_missing_film_does_not_create_a_task(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch)
    _account(session, "acc-dy", "douyin", "抖音号")
    job = _job(session, with_video=False)
    from services.premium_video.publish_task import create_publish_task

    result = create_publish_task(session, job, {"title": "标题", "platform": "抖音"})
    assert result["ok"] is False
    assert "成片还没有" in result["note"]
    assert session.query(PublishJob).count() == 0
    session.close()


def test_beijing_time_is_stored_as_utc(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch)
    _account(session, "acc-dy", "douyin", "抖音号")
    job = _job(session)
    from services.premium_video.publish_task import create_publish_task

    beijing_timezone = timezone(timedelta(hours=8))
    scheduled_beijing = (datetime.now(beijing_timezone) + timedelta(days=1)).replace(
        hour=8,
        minute=0,
        second=0,
        microsecond=0,
    )
    result = create_publish_task(session, job, {
        "platform": "抖音",
        "scheduled_at": scheduled_beijing.replace(tzinfo=None).isoformat(timespec="seconds"),
        "tags": ["人工智能"],
    })
    assert result["ok"] is True
    assert f"北京时间 {scheduled_beijing:%Y-%m-%d %H:%M}" in result["note"]
    stored = session.query(PublishJob).one()
    expected_utc = scheduled_beijing.astimezone(timezone.utc).replace(tzinfo=None)
    assert stored.scheduled_at == expected_utc
    assert stored.title == "片头标题"
    assert stored.video_path == "data/premium-videos/job1.mp4"
    assert stored.source_type == "premium_video"
    assert stored.status == "pending"
    session.close()


def test_past_time_is_rejected(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch)
    _account(session, "acc-dy", "douyin", "抖音号")
    job = _job(session)
    from services.premium_video.publish_task import create_publish_task

    result = create_publish_task(session, job, {"scheduled_at": "2020-01-01T08:00:00"})
    assert result["ok"] is False
    assert "晚于当前时间" in result["note"]
    assert session.query(PublishJob).count() == 0
    session.close()


def test_several_accounts_wait_for_a_choice(tmp_path, monkeypatch):
    session = _session(tmp_path, monkeypatch)
    _account(session, "acc-dy", "douyin", "抖音号")
    _account(session, "acc-wx", "wechat_channels", "视频号")
    session.commit()
    job = _job(session)
    from services.premium_video.publish_task import create_publish_task

    listed = create_publish_task(session, job, {"title": "标题"})
    assert listed["ok"] is True
    assert "告诉我发到哪一个" in listed["note"]
    assert "acc-dy" in listed["note"]
    assert session.query(PublishJob).count() == 0

    created = create_publish_task(session, job, {"title": "标题", "platform": "视频号"})
    assert created["ok"] is True
    stored = session.query(PublishJob).one()
    assert stored.account_id == "acc-wx"
    assert stored.scheduled_at is None
    session.close()
