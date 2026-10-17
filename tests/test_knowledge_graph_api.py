from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.knowledge_graph_routes import router
from services.knowledge_graph import config as kg_config
from services.knowledge_graph.config import set_knowledge_graph_enabled


def test_enable_writes_local_file_only(tmp_path, monkeypatch):
    base = tmp_path / "knowledge_graph.yaml"
    local = tmp_path / "knowledge_graph.local.yaml"
    base.write_text(
        "enabled: false\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", local)
    set_knowledge_graph_enabled(True)
    assert "enabled: true" in local.read_text(encoding="utf-8")
    assert "enabled: false" in base.read_text(encoding="utf-8")


def test_status_endpoint_reports_disabled(monkeypatch, tmp_path):
    base = tmp_path / "knowledge_graph.yaml"
    base.write_text(
        "enabled: false\ndaily_extract_cap: 40\nmax_pending: 100\nmin_content_chars: 200\nmin_alias_chars: 3\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", tmp_path / "missing.yaml")
    app = FastAPI()
    app.include_router(router)
    res = TestClient(app).get("/api/knowledge-graph/status")
    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is False
    assert body["done_today"] == 0
    assert body["pending"] == 0
    assert body["pgvector"] is False


def test_backfill_skips_short_text_and_stops_at_pending_cap(monkeypatch):
    from datetime import datetime

    from services.knowledge_graph.jobs import enqueue_backfill
    from src.db.models.ingestion import MediaGenerationJob
    from src.db.models.knowledge_graph import KgExtractionJob
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {
            "enabled": True,
            "max_pending": 1,
            "min_content_chars": 200,
            "daily_extract_cap": 40,
        },
    )
    make_article(
        session,
        canonical_url="https://example.com/new",
        title="新",
        content_text="甲" * 200,
        published_at=datetime(2026, 10, 17),
    )
    make_article(
        session,
        canonical_url="https://example.com/old",
        title="旧",
        content_text="乙" * 200,
        published_at=datetime(2026, 10, 16),
    )
    make_article(
        session,
        canonical_url="https://example.com/short",
        title="短",
        content_text="太短",
        published_at=datetime(2026, 10, 18),
    )
    result = enqueue_backfill(session)
    session.commit()
    assert result["enqueued"] == 1
    assert result["skipped_pending_full"] == 1
    jobs = session.query(KgExtractionJob).all()
    assert len(jobs) == 2
    assert {job.status for job in jobs} == {"pending", "skipped"}
    assert session.query(MediaGenerationJob).count() == 0


def test_disabled_backfill_creates_nothing(monkeypatch):
    from services.knowledge_graph.jobs import enqueue_backfill
    from src.db.models.knowledge_graph import KgExtractionJob
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {
            "enabled": False,
            "max_pending": 100,
            "min_content_chars": 200,
            "daily_extract_cap": 40,
        },
    )
    make_article(session, content_text="甲" * 200)
    assert enqueue_backfill(session)["enqueued"] == 0
    assert session.query(KgExtractionJob).count() == 0


def test_manual_reset_of_done_job(monkeypatch):
    from services.knowledge_graph.jobs import enqueue_manual
    from src.db.models.knowledge_graph import KgExtractionJob
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {
            "enabled": True,
            "max_pending": 100,
            "min_content_chars": 200,
            "daily_extract_cap": 40,
        },
    )
    article = make_article(session, content_text="甲" * 200)
    first = enqueue_manual(session, article.id)
    job = session.get(KgExtractionJob, first["job_id"])
    job.status = "done"
    job.attempt = 2
    session.commit()
    again = enqueue_manual(session, article.id)
    session.refresh(job)
    assert again["job_id"] == job.id
    assert job.status == "pending"
    assert job.attempt == 0

