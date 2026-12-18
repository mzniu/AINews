"""API for media generation (出片) job list and detail."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from services.ingestion.media_job_service import enqueue_media_job
from services.ingestion.registry import sync_sources_to_db
from src.db.engine import get_engine, get_session_factory, init_db
from src.db.models.ingestion import IngestedArticle


def _load_ingestion_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_media_jobs", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def media_jobs_client(tmp_path, monkeypatch):
    db_path = tmp_path / "media_jobs_api.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    sync_sources_to_db(session)
    session.flush()
    session.add(
        IngestedArticle(
            id="art1",
            source_id="aitnt_travel",
            canonical_url="https://example.com/1",
            title="Test article",
            content_text="body",
        )
    )
    session.commit()
    job = enqueue_media_job(
        session,
        "art1",
        trigger_reason="manual",
        final_grade="B",
        final_total=70.0,
    )
    assert job is not None
    job.status = "failed"
    job.error_message = "prepare_video: test"
    job.payload_json = json.dumps(
        {
            "success": False,
            "steps": {"prepare_video": {"skipped": True}},
            "errors": ["prepare_video: test"],
        },
        ensure_ascii=False,
    )
    session.commit()
    session.close()

    app = FastAPI()
    app.include_router(_load_ingestion_router())
    return TestClient(app)


def test_ingestion_health_includes_worker_queue(media_jobs_client):
    res = media_jobs_client.get("/api/ingestion/health")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert "worker_reachable" in body
    assert "media_pending_count" in body
    assert "media_running_count" in body
    assert "restart_supported" in body


def test_restart_ingestion_worker_embedded(media_jobs_client, monkeypatch):
    monkeypatch.setenv("INGESTION_WORKER_MODE", "embedded")
    res = media_jobs_client.post("/api/ingestion/worker/restart")
    assert res.status_code == 200
    body = res.json()
    assert body["restarted"] is True
    assert body["worker_reachable"] is True


def test_restart_ingestion_worker_separate_rejected(media_jobs_client, monkeypatch):
    monkeypatch.setenv("INGESTION_WORKER_MODE", "separate")
    res = media_jobs_client.post("/api/ingestion/worker/restart")
    assert res.status_code == 409


def test_list_media_jobs(media_jobs_client):
    res = media_jobs_client.get("/api/ingestion/media-jobs")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["total"] >= 1
    assert any(item["article_id"] == "art1" for item in body["items"])


def test_media_job_list_uses_one_grouped_status_count(media_jobs_client):
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = media_jobs_client.get("/api/ingestion/media-jobs")
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert response.status_code == 200
    assert response.json()["pending_count"] == 0
    assert response.json()["running_count"] == 0
    assert len(statements) == 4


def test_list_media_jobs_pending_running_counts(media_jobs_client):
    session = get_session_factory()()
    for i in range(2, 5):
        aid = f"art{i}"
        if session.get(IngestedArticle, aid) is None:
            session.add(
                IngestedArticle(
                    id=aid,
                    source_id="aitnt_travel",
                    canonical_url=f"https://example.com/{i}",
                    title=f"Article {i}",
                    content_text="body",
                )
            )
    session.flush()
    for i in range(2, 5):
        enqueue_media_job(
            session,
            f"art{i}",
            trigger_reason=f"batch-{i}",
            final_grade="B",
            final_total=70.0,
        )
    session.commit()
    session.close()

    res = media_jobs_client.get("/api/ingestion/media-jobs")
    body = res.json()
    assert body["pending_count"] >= 3
    assert body["running_count"] == 0
    assert body["active_count"] == body["pending_count"] + body["running_count"]


def test_cancel_pending_media_job(media_jobs_client):
    session = get_session_factory()()
    job = enqueue_media_job(
        session,
        "art1",
        trigger_reason="to-cancel",
        final_grade="B",
        final_total=70.0,
        force=True,
    )
    assert job is not None
    job_id = job.id
    session.commit()
    session.close()

    res = media_jobs_client.post(f"/api/ingestion/media-jobs/{job_id}/cancel")
    assert res.status_code == 200
    assert res.json()["was_running"] is False

    detail = media_jobs_client.get(f"/api/ingestion/media-jobs/{job_id}").json()["job"]
    assert detail["status"] == "failed"
    assert detail["error_message"] == "用户取消"


def test_retry_failed_media_job_enqueues_new(media_jobs_client):
    list_res = media_jobs_client.get("/api/ingestion/media-jobs")
    job_id = list_res.json()["items"][0]["id"]
    res = media_jobs_client.post(f"/api/ingestion/media-jobs/{job_id}/retry")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["enqueued"] is True
    assert body["job_id"]
    assert body["source_job_id"] == job_id


def test_retry_active_media_job_rejected(media_jobs_client):
    session = get_session_factory()()
    job = enqueue_media_job(
        session,
        "art1",
        trigger_reason="active",
        final_grade="B",
        final_total=70.0,
        force=True,
    )
    assert job is not None
    job_id = job.id
    session.commit()
    session.close()
    res = media_jobs_client.post(f"/api/ingestion/media-jobs/{job_id}/retry")
    assert res.status_code == 409


def test_get_media_job_detail(media_jobs_client):
    list_res = media_jobs_client.get("/api/ingestion/media-jobs")
    job_id = list_res.json()["items"][0]["id"]
    res = media_jobs_client.get(f"/api/ingestion/media-jobs/{job_id}")
    assert res.status_code == 200
    job = res.json()["job"]
    assert job["id"] == job_id
    assert job["pipeline_result"]["errors"] == ["prepare_video: test"]
