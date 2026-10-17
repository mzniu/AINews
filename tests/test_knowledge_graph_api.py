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
