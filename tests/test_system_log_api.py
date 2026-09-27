"""System log list/tail API."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_system_logs_list_and_tail(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "ainews.1.log").write_text("line-a\nline-b\n", encoding="utf-8")
    (log_dir / "backend.log").write_text("backend-start\n", encoding="utf-8")

    from api.routes.system_log_routes import router

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    listed = client.get("/api/system/logs")
    assert listed.status_code == 200
    body = listed.json()
    assert len(body["files"]) == 2
    assert body["default_file"] in {"ainews.1.log", "backend.log"}

    tail = client.get("/api/system/logs/tail", params={"name": "ainews.1.log", "lines": 10})
    assert tail.status_code == 200
    assert "line-b" in tail.json()["text"]

    bad = client.get("/api/system/logs/tail", params={"name": "../secret.log"})
    assert bad.status_code == 400
