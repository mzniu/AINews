"""Tests for ingestion job enqueue helpers."""
from __future__ import annotations

from datetime import datetime, timedelta

from services.ingestion.job_enqueue import (
    claim_next_ingestion_job,
    enqueue_article_recrawl,
    enqueue_ingestion_job,
    find_active_article_recrawl_job,
    find_active_ingestion_job,
)
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import IngestionJob, IngestionSource


def test_enqueue_ingestion_job_is_idempotent(tmp_path, monkeypatch):
    db_path = tmp_path / "enqueue.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="src1",
            slug="src1",
            display_name="Test",
            adapter_class="test",
            enabled=True,
        )
    )
    session.commit()

    job1, created1 = enqueue_ingestion_job(session, source_id="src1", job_type="scheduled")
    job2, created2 = enqueue_ingestion_job(session, source_id="src1", job_type="scheduled")

    assert created1 is True
    assert created2 is False
    assert job1 is not None and job2 is not None
    assert job1.id == job2.id
    assert session.query(IngestionJob).filter_by(source_id="src1").count() == 1
    assert find_active_ingestion_job(session, "src1") is not None


def test_enqueue_article_recrawl_is_idempotent(tmp_path, monkeypatch):
    db_path = tmp_path / "enqueue_recrawl.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="src1",
            slug="src1",
            display_name="Test",
            adapter_class="test",
            enabled=True,
        )
    )
    session.commit()

    job1, created1 = enqueue_article_recrawl(session, article_id="art1", source_id="src1")
    job2, created2 = enqueue_article_recrawl(session, article_id="art1", source_id="src1")

    assert created1 is True
    assert created2 is False
    assert job1 is not None and job2 is not None
    assert job1.id == job2.id
    assert job1.job_type == "article_recrawl"
    assert find_active_article_recrawl_job(session, "art1") is not None


def _source(session, source_id: str) -> None:
    session.add(
        IngestionSource(
            id=source_id,
            slug=source_id,
            display_name=source_id,
            adapter_class="test",
            enabled=True,
        )
    )


def test_overdue_source_crawl_outranks_hot_radar_discovery(tmp_path, monkeypatch):
    db_path = tmp_path / "claim_priority.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    _source(session, "aiera_asi")
    _source(session, "sina_tech")
    session.commit()

    now = datetime.utcnow()
    discovery = IngestionJob(
        job_type="hot_radar_discovery",
        source_id="sina_tech",
        status="pending",
    )
    discovery.created_at = now
    scheduled = IngestionJob(
        job_type="scheduled",
        source_id="aiera_asi",
        status="pending",
    )
    scheduled.created_at = now - timedelta(minutes=10)
    session.add_all([discovery, scheduled])
    session.commit()

    claimed = claim_next_ingestion_job(session)
    assert claimed is not None
    assert claimed.source_id == "aiera_asi"
    assert claimed.job_type == "scheduled"
    assert claimed.status == "running"
