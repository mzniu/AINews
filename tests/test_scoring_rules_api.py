"""API routes for scoring rules settings and preview."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.db.engine import init_db


def _load_ingestion_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_rules", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "scoring_rules_api.db"
    resource_config = tmp_path / "resources" / "config"
    base_path = resource_config / "article_scoring.yaml"
    local_path = tmp_path / "config" / "article_scoring.local.yaml"
    resource_config.mkdir(parents=True)
    base_path.write_text(
        yaml.safe_dump(
            {"breakthrough_signals": ["首发"], "ai_relevance_keywords": ["AI"]},
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DISABLE_EFFECTIVE_CONFIG", "1")
    monkeypatch.setattr("services.ingestion.scoring_settings.SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.scoring_settings.SCORING_LOCAL_PATH", local_path)
    monkeypatch.setattr("services.ingestion.scoring_rules_settings.SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.scoring_rules_settings.SCORING_LOCAL_PATH", local_path)
    init_db()
    app = FastAPI()
    app.include_router(_load_ingestion_router())
    return TestClient(app)


def test_get_scoring_rules(client):
    resp = client.get("/api/ingestion/scoring/rules")
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert any(row["key"] == "breakthrough_signals" for row in data["signal_lists"])


def test_put_scoring_rules_patch(client):
    resp = client.put(
        "/api/ingestion/scoring/rules",
        json={"patch": {"breakthrough_signals": ["专利", "首发"]}},
    )
    assert resp.status_code == 200
    get_resp = client.get("/api/ingestion/scoring/rules")
    lists = {r["key"]: r for r in get_resp.json()["signal_lists"]}
    assert lists["breakthrough_signals"]["values"] == ["专利", "首发"]


def test_post_scoring_preview(client):
    resp = client.post(
        "/api/ingestion/scoring/preview",
        json={
            "title": "AI芯片新突破",
            "summary": "摘要",
            "rules_patch": {"ai_relevance_keywords": ["AI", "芯片", "大模型"]},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["preview"]["industry_grade"] in {"S", "A", "B", "C", "D"}
