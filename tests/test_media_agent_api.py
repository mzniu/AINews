import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.routes.media_agent_routes import get_db, router
from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource
import src.db.models.ingestion  # noqa: F401
import src.db.models.media_agent  # noqa: F401


def _client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override():
        db = factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = override
    return TestClient(app), factory


def test_media_agent_http_flow(monkeypatch):
    client, factory = _client()
    session = factory()
    session.add(IngestionSource(id="src", slug="src", display_name="src", adapter_class="manual", enabled=False))
    article = IngestedArticle(
        source_id="src",
        canonical_url="https://example.com/a",
        title="示例稿",
        content_text="标题",
        video_draft_json=json.dumps({"main_line1": "标题"}, ensure_ascii=False),
    )
    session.add(article)
    session.commit()
    article_id = article.id
    session.close()

    created = client.post("/api/media-agent/works").json()
    assert created["status_label"] == "待选素材"
    opened = client.post("/api/media-agent/works/open", json={"article_id": article_id}).json()
    again = client.post("/api/media-agent/works/open", json={"article_id": article_id}).json()
    assert opened["id"] == again["id"]
    edited = client.post(f"/api/media-agent/works/{opened['id']}/edited-fields", json={"field": "summary"}).json()
    assert "summary" in edited["edited_fields"]
    rendered = client.post(f"/api/media-agent/works/{opened['id']}/render").json()
    assert rendered["enqueued"] is True
    assert rendered["confirm"] is False

    monkeypatch.setattr(
        "api.routes.media_agent_routes.default_complete",
        lambda messages: json.dumps(
            {"say": "先看计划", "plan": ["找稿", "写文案", "出片"], "tool": {"name": "search_articles", "arguments": {}}}
        ),
    )
    client.post(f"/api/media-agent/works/{opened['id']}/mode", json={"mode": "plan"})
    planned = client.post(f"/api/media-agent/works/{opened['id']}/messages", json={"text": "做一条"}).json()
    assert planned["plan"] == ["找稿", "写文案", "出片"]
