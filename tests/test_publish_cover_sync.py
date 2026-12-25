"""Pending publish jobs and previews follow a regenerated cover."""
from __future__ import annotations

import time

from services.publishing.auto_publish import sync_pending_publish_covers
from services.publishing.content_preview import cover_web_url
from services.publishing.path_guard import cover_display_revision
from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource
from src.db.models.publishing import PublishJob, PublisherAccount
from src.utils.paths import get_data_dir


def _use_data_dir(monkeypatch, path):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(path))
    get_data_dir.cache_clear()


def test_cover_display_revision_changes_when_file_is_rewritten(tmp_path, monkeypatch):
    _use_data_dir(monkeypatch, tmp_path)
    cover = tmp_path / "publish" / "covers" / "art_cover.jpg"
    cover.parent.mkdir(parents=True)
    cover.write_bytes(b"old-cover")
    first = cover_display_revision("data/publish/covers/art_cover.jpg")
    time.sleep(0.02)
    cover.write_bytes(b"new-cover-bytes")
    second = cover_display_revision("data/publish/covers/art_cover.jpg")
    assert first
    assert second
    assert first != second


def test_cover_web_url_includes_revision(tmp_path, monkeypatch):
    _use_data_dir(monkeypatch, tmp_path)
    cover = tmp_path / "publish" / "covers" / "art_cover.jpg"
    cover.parent.mkdir(parents=True)
    cover.write_bytes(b"cover")
    url = cover_web_url("data/publish/covers/art_cover.jpg")
    assert url.startswith("/data/publish/covers/art_cover.jpg?v=")
    assert url.split("?v=", 1)[1] == cover_display_revision("data/publish/covers/art_cover.jpg")


def test_sync_pending_publish_covers_updates_queued_jobs(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    _use_data_dir(monkeypatch, tmp_path)
    cover = tmp_path / "publish" / "covers" / "art1_cover.jpg"
    cover.parent.mkdir(parents=True)
    cover.write_bytes(b"new-cover")

    engine = create_engine(f"sqlite:///{(tmp_path / 'pub.db').as_posix()}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(
        IngestionSource(
            id="src1",
            slug="test",
            display_name="Test",
            adapter_class="test",
            enabled=True,
        )
    )
    article = IngestedArticle(
        id="art1",
        source_id="src1",
        canonical_url="https://example.com/a1",
        title="封面",
        generated_cover_path="data/publish/covers/art1_cover.jpg",
        generated_video_path="data/videos/art1.mp4",
    )
    session.add(article)
    wechat = PublisherAccount(
        id="acc-wx",
        platform="wechat_channels",
        nickname="wx",
        session_path="data/publish/sessions/wx.json",
        status="active",
    )
    douyin = PublisherAccount(
        id="acc-dy",
        platform="douyin",
        nickname="dy",
        session_path="data/publish/sessions/dy.json",
        status="active",
    )
    session.add_all([wechat, douyin])
    pending = PublishJob(
        id="job-pending",
        account_id=wechat.id,
        video_path="data/videos/art1.mp4",
        title="旧标题",
        cover_path="data/publish/covers/old_cover.jpg",
        source_type="ingestion",
        source_id="art1",
        status="pending",
    )
    published = PublishJob(
        id="job-done",
        account_id=wechat.id,
        video_path="data/videos/art1.mp4",
        title="已发",
        cover_path="data/publish/covers/old_cover.jpg",
        source_type="ingestion",
        source_id="art1",
        status="succeeded",
    )
    douyin_job = PublishJob(
        id="job-dy",
        account_id=douyin.id,
        video_path="data/videos/art1.mp4",
        title="抖音",
        cover_path=None,
        source_type="ingestion",
        source_id="art1",
        status="pending",
    )
    session.add_all([pending, published, douyin_job])
    session.commit()

    updated = sync_pending_publish_covers(session, article)
    session.commit()

    assert updated == 1
    assert session.get(PublishJob, "job-pending").cover_path == "data/publish/covers/art1_cover.jpg"
    assert session.get(PublishJob, "job-pending").title == "旧标题"
    assert session.get(PublishJob, "job-done").cover_path == "data/publish/covers/old_cover.jpg"
    assert session.get(PublishJob, "job-dy").cover_path is None
    session.close()
