import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.routes.media_agent_routes import get_db, router
from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource
from src.db.models.premium_video import PremiumVideoJob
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


def test_hot_list_keeps_the_link_and_matched_article(monkeypatch):
    client, _factory = _client()

    def view(_db):
        return {"items": [
            {
                "title": '带"引号"的热榜',
                "url": "https://example.com/hot?a=1&b=2",
                "matched_article_id": "art-1",
            },
            {"title": "只有链接", "url": "https://example.com/only"},
            {"title": ""},
        ]}

    monkeypatch.setattr(
        "services.ingestion.hot_radar_service.get_hot_radar_snapshot_view",
        view,
    )
    payload = client.get("/api/media-agent/hot").json()
    assert payload["items"] == [
        {
            "title": '带"引号"的热榜',
            "url": "https://example.com/hot?a=1&b=2",
            "article_id": "art-1",
        },
        {"title": "只有链接", "url": "https://example.com/only", "article_id": ""},
    ]


def test_pasted_article_opens_the_selected_production_mode(monkeypatch):
    client, factory = _client()
    calls = []

    def fetch(url):
        calls.append(url)
        return {"title": "示例稿", "content_text": "正文"}

    monkeypatch.setattr("api.routes.media_agent_routes.fetch_page", fetch)
    url = "https://example.com/news"
    path = "/api/media-agent/paste"
    normal = client.post(path, json={"url": url}).json()
    digital_request = {"url": url, "production_mode": "digital_human_news"}
    digital = client.post(path, json=digital_request).json()
    repeated = client.post(path, json=digital_request).json()

    assert normal["article_id"] == digital["article_id"]
    assert normal["job_id"] != digital["job_id"] == repeated["job_id"]
    assert calls == [url]
    with factory() as db:
        assert json.loads(db.get(PremiumVideoJob, digital["job_id"]).plan_json)["production_mode"] == "digital_human_news"
    assert client.post(path, json={"url": url, "production_mode": "unknown"}).status_code == 422


def test_created_work_is_visible_before_the_response_finishes(tmp_path):
    import anyio
    from sqlalchemy import text

    db_path = tmp_path / "agent.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    reader = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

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
    seen = {}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            with reader.connect() as conn:
                seen["count"] = conn.execute(text("SELECT COUNT(*) FROM media_agent_works")).scalar()
                seen["status"] = message["status"]

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/media-agent/works",
        "raw_path": b"/api/media-agent/works",
        "query_string": b"",
        "headers": [],
        "client": ("test", 50000),
        "server": ("test", 80),
    }
    anyio.run(app, scope, receive, send)
    assert seen["status"] == 200
    assert seen["count"] == 1
