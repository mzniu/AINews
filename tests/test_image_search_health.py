from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.health_routes import router as health_router
from src.db.engine import init_db


def test_health_includes_image_search_fields(tmp_path, monkeypatch):
    db_path = tmp_path / "h.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    app = FastAPI()
    app.include_router(health_router)
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["image_search_capability"] == "disabled"
    assert data["pgvector_enabled"] is False
    assert "image_embeddings" in data
    assert "image_search_index" in data
