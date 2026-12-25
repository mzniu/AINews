"""API and page for the crawl job queue."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from services.ingestion.registry import sync_sources_to_db
from src.db.engine import get_engine, get_session_factory, init_db
from src.db.models.ingestion import IngestionJob


def _load_ingestion_router():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_crawl_jobs", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def crawl_jobs_client(tmp_path, monkeypatch):
    db_path = tmp_path / "crawl_jobs_api.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    sync_sources_to_db(session)
    now = datetime(2026, 10, 20, 0, 0, 0)
    session.add(
        IngestionJob(
            id="old-pending",
            job_type="scheduled",
            source_id="qbitai",
            status="pending",
            created_at=now - timedelta(hours=5),
            payload_json="{}",
        )
    )
    session.add(
        IngestionJob(
            id="new-done",
            job_type="hot_radar_discovery",
            source_id="kr36_ai",
            status="succeeded",
            created_at=now,
            payload_json=json.dumps(
                {"title": "热榜标题", "url": "https://example.com/a", "result": {"seen": 2, "new": 1, "failed": 0}},
                ensure_ascii=False,
            ),
        )
    )
    session.commit()
    session.close()

    app = FastAPI()
    app.include_router(_load_ingestion_router())
    return TestClient(app)


def test_list_crawl_jobs_puts_pending_first(crawl_jobs_client):
    res = crawl_jobs_client.get("/api/ingestion/crawl-jobs")
    assert res.status_code == 200
    body = res.json()
    assert body["pending_count"] == 1
    assert body["running_count"] == 0
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == ["old-pending", "new-done"]
    done = body["items"][1]
    assert done["excerpt"] == "看到 2 · 新增 1"
    assert done["source_name"]


def test_crawl_job_list_uses_one_grouped_status_count(crawl_jobs_client):
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = crawl_jobs_client.get("/api/ingestion/crawl-jobs")
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert response.status_code == 200
    assert response.json()["pending_count"] == 1
    assert len(statements) == 4


def test_filter_crawl_jobs_by_type(crawl_jobs_client):
    res = crawl_jobs_client.get("/api/ingestion/crawl-jobs", params={"job_type": "scheduled", "status": "pending"})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == "old-pending"
    assert body["pending_count"] == 1


def test_crawl_job_detail_includes_payload(crawl_jobs_client):
    res = crawl_jobs_client.get("/api/ingestion/crawl-jobs/new-done")
    assert res.status_code == 200
    job = res.json()["job"]
    assert job["title"] == "热榜标题"
    assert job["url"] == "https://example.com/a"
    assert job["result"]["new"] == 1
    assert "热榜标题" in job["payload_text"]
    assert job["progress_log"] == ""


def test_crawl_job_detail_includes_progress_log(crawl_jobs_client, tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    from services.ingestion.crawl_progress import append_crawl_progress

    append_crawl_progress("new-done", "开始抓取 示例来源")
    append_crawl_progress("new-done", "下载配图 1/2")
    res = crawl_jobs_client.get("/api/ingestion/crawl-jobs/new-done")
    assert res.status_code == 200
    log = res.json()["job"]["progress_log"]
    assert "开始抓取 示例来源" in log
    assert "下载配图 1/2" in log
    get_data_dir.cache_clear()


def test_crawl_job_detail_missing(crawl_jobs_client):
    res = crawl_jobs_client.get("/api/ingestion/crawl-jobs/missing")
    assert res.status_code == 404


def test_health_includes_crawl_queue(crawl_jobs_client):
    res = crawl_jobs_client.get("/api/ingestion/health")
    assert res.status_code == 200
    body = res.json()
    assert body["crawl_pending_count"] == 1
    assert body["crawl_running_count"] == 0
    assert body["crawl_concurrency"] == 2
    assert "restart_supported" in body


def test_crawl_jobs_page_exists():
    root = Path(__file__).resolve().parents[1]
    html = (root / "static" / "crawl_jobs.html").read_text(encoding="utf-8")
    js = (root / "static" / "js" / "crawl_jobs.js").read_text(encoding="utf-8")
    nav = (root / "static" / "js" / "shared" / "app_nav.js").read_text(encoding="utf-8")
    tabs = (root / "static" / "js" / "shared" / "tab_session.js").read_text(encoding="utf-8")
    assert "抓取任务" in html
    assert "restartWorkerBtn" in html
    assert "/api/ingestion/crawl-jobs" in js
    assert "详细日志" in js
    assert "jobProgressLog" in js
    assert "/api/ingestion/worker/restart" in js
    assert "/crawl-jobs" in nav
    assert '"/crawl-jobs": "抓取任务"' in tabs
