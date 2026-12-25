from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.publishing.job_recovery import (
    has_pending_qr_login,
    has_publish_job_due_within,
    load_stale_job_minutes,
    recover_interrupted_publish_jobs,
    recover_stale_comment_reply_runs,
    recover_stale_publish_jobs,
    recover_stale_qr_sessions,
)
from src.db.engine import Base
from src.db.models.publishing import (
    CommentReplyRun,
    PublishJob,
    PublisherAccount,
    QrLoginSession,
)


def _session():
    import src.db.models.ingestion  # noqa: F401

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_load_stale_job_minutes_at_least_upload_timeout_plus_buffer(monkeypatch):
    monkeypatch.setattr(
        "services.publishing.job_recovery.load_publishing_yaml",
        lambda: {"defaults": {"stale_job_minutes": 15, "upload_timeout_sec": 600}},
    )
    assert load_stale_job_minutes() >= 25


def test_recovers_uploading_to_pending_on_worker_restart():
    session = _session()
    session.add(
        PublisherAccount(
            id="a1",
            platform="wechat_channels",
            platform_uid="u1",
            session_path="data/publish/sessions/a1.enc",
        )
    )
    job = PublishJob(
        id="j3",
        account_id="a1",
        video_path="data/videos/x.mp4",
        title="t",
        status="uploading",
        started_at=datetime.utcnow() - timedelta(minutes=2),
    )
    session.add(job)
    session.commit()
    assert recover_interrupted_publish_jobs(session) == 1
    session.refresh(job)
    assert job.status == "pending"
    assert job.started_at is None


def test_marks_stale_uploading_job_failed():
    session = _session()
    session.add(
        PublisherAccount(
            id="a1",
            platform="wechat_channels",
            platform_uid="u1",
            session_path="data/publish/sessions/a1.enc",
        )
    )
    job = PublishJob(
        id="j1",
        account_id="a1",
        video_path="data/videos/x.mp4",
        title="t",
        status="uploading",
        started_at=datetime.utcnow() - timedelta(minutes=20),
    )
    session.add(job)
    session.commit()
    assert recover_stale_publish_jobs(session, stale_minutes=15) == 1
    session.refresh(job)
    assert job.status == "failed"
    assert "重试" in (job.error_message or "")


def test_recent_uploading_job_not_recovered():
    session = _session()
    session.add(
        PublisherAccount(
            id="a1",
            platform="wechat_channels",
            platform_uid="u1",
            session_path="data/publish/sessions/a1.enc",
        )
    )
    job = PublishJob(
        id="j2",
        account_id="a1",
        video_path="data/videos/x.mp4",
        title="t",
        status="uploading",
        started_at=datetime.utcnow() - timedelta(minutes=2),
    )
    session.add(job)
    session.commit()
    assert recover_stale_publish_jobs(session, stale_minutes=15) == 0
    session.refresh(job)
    assert job.status == "uploading"


def test_marks_stale_qr_session_expired():
    session = _session()
    row = QrLoginSession(
        id="q1",
        platform="wechat_channels",
        status="processing",
        created_at=datetime.utcnow() - timedelta(minutes=10),
    )
    session.add(row)
    session.commit()
    assert recover_stale_qr_sessions(session, stale_minutes=5) == 1
    session.refresh(row)
    assert row.status == "expired"


def test_marks_interrupted_comment_reply_runs_failed():
    session = _session()
    stale = CommentReplyRun(
        id="run-stale",
        status="running",
        started_at=datetime.utcnow() - timedelta(hours=3),
    )
    recent = CommentReplyRun(
        id="run-recent",
        status="running",
        started_at=datetime.utcnow() - timedelta(minutes=5),
    )
    session.add_all([stale, recent])
    session.commit()

    assert recover_stale_comment_reply_runs(session, stale_minutes=60) == 1

    session.refresh(stale)
    session.refresh(recent)
    assert stale.status == "failed"
    assert stale.finished_at is not None
    assert stale.error_summary == "评论扫描在工作进程重启前未完成"
    assert recent.status == "running"
    assert recent.finished_at is None


def test_detects_publish_jobs_due_within_priority_window():
    session = _session()
    session.add(
        PublisherAccount(
            id="a1",
            platform="douyin",
            platform_uid="u1",
            session_path="data/publish/sessions/a1.enc",
        )
    )
    job = PublishJob(
        id="j1",
        account_id="a1",
        video_path="data/videos/x.mp4",
        title="t",
        status="pending",
        scheduled_at=datetime.utcnow() + timedelta(minutes=10),
    )
    session.add(job)
    session.commit()

    assert has_publish_job_due_within(session, minutes=20)

    job.scheduled_at = datetime.utcnow() + timedelta(minutes=25)
    session.commit()
    assert has_publish_job_due_within(session, minutes=20) is False


def test_has_pending_qr_login():
    session = _session()
    assert has_pending_qr_login(session) is False
    session.add(
        QrLoginSession(
            id="q2",
            platform="wechat_channels",
            status="pending",
        )
    )
    session.commit()
    assert has_pending_qr_login(session) is True
    session.add(
        QrLoginSession(
            id="q3",
            platform="douyin",
            status="processing",
        )
    )
    session.commit()
    assert has_pending_qr_login(session) is True
