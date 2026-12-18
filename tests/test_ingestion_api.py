"""Ingestion API smoke tests (load router module directly to avoid api.routes __init__)."""
import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.ingestion.registry import sync_sources_to_db
from src.db.engine import init_db, get_session_factory


def _load_ingestion_module():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_isolated", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test_api.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    with get_session_factory()() as session:
        sync_sources_to_db(session)
        session.commit()
    app = FastAPI()
    route_module = _load_ingestion_module()
    app.include_router(route_module.router)
    app.state.ingestion_route_module = route_module
    return TestClient(app)


def test_list_sources(client):
    resp = client.get("/api/ingestion/sources")
    assert resp.status_code == 200
    data = resp.json()
    assert any(s["id"] == "aitnt_travel" for s in data)


def test_enqueue_run(client):
    resp = client.post("/api/ingestion/sources/aitnt_travel/run")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["job_id"]


def test_enqueue_article_recrawl(client):
    from src.db.models.ingestion import IngestedArticle

    session = get_session_factory()()
    session.add(
        IngestedArticle(
            id="art_recrawl",
            source_id="aitnt_travel",
            canonical_url="http://travel.aitntnews.com/newshow.asp?newsid=1",
            title="recrawl me",
        )
    )
    session.commit()
    session.close()

    resp = client.post("/api/ingestion/articles/art_recrawl/recrawl")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["job_id"]
    assert body["created"] is True


def test_article_shadow_paths_keep_legacy_response_on_incomplete_or_failed_candidate(
    client, monkeypatch
):
    from services.industry.constants import DEFAULT_INDUSTRY_ID
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import ArticleImage, IngestedArticle, Story, StoryArticle

    session = get_session_factory()()
    primary = IngestedArticle(
        id="shadow-primary",
        source_id="aitnt_travel",
        canonical_url="https://example.test/shadow-primary",
        title="Shadow primary",
        industry_id=DEFAULT_INDUSTRY_ID,
    )
    related = IngestedArticle(
        id="shadow-related",
        source_id="aitnt_travel",
        canonical_url="https://example.test/shadow-related",
        title="Shadow related",
        industry_id=DEFAULT_INDUSTRY_ID,
    )
    story = Story(
        canonical_title="Shadow response story",
        primary_article_id=primary.id,
        topic_keywords_json="[]",
    )
    session.add_all([primary, related, story])
    session.flush()
    primary.story_id = story.id
    related.story_id = story.id
    session.add_all(
        [
            StoryArticle(story_id=story.id, article_id=primary.id, role="primary", similarity_score=1.0),
            StoryArticle(story_id=story.id, article_id=related.id, role="related", similarity_score=0.9),
            ArticleImage(
                article_id=related.id,
                original_url="https://example.test/shadow.jpg",
                local_path="data/shadow.jpg",
                download_status="ok",
                sort_order=0,
            ),
        ]
    )
    session.commit()
    story_id = story.id
    primary_id = primary.id
    related_id = related.id
    session.close()

    routes = client.app.state.ingestion_route_module
    monkeypatch.setenv("AINEWS_ARTICLE_BATCH_READS", "shadow")
    monkeypatch.setattr(routes, "load_articles_for_brief", lambda *_args, **_kwargs: {})

    story_response = client.get(f"/api/ingestion/stories/{story_id}/articles")
    related_response = client.get(f"/api/ingestion/articles/{primary_id}/related")
    assert story_response.status_code == 200
    assert related_response.status_code == 200
    assert [row["id"] for row in story_response.json()["articles"]] == [primary_id, related_id]
    assert [row["id"] for row in related_response.json()["articles"]] == [related_id]
    assert related_response.json()["articles"][0]["image_count"] == 1

    def fail_candidate(*_args, **_kwargs):
        raise RuntimeError("simulated candidate read failure")

    monkeypatch.setattr(routes, "load_article_image_info", fail_candidate)
    list_response = client.get(
        "/api/ingestion/articles",
        params={"industry_id": DEFAULT_INDUSTRY_ID, "limit": 10},
    )
    assert list_response.status_code == 200
    listed = {row["id"]: row for row in list_response.json()["articles"]}
    assert listed[related_id]["image_count"] == 1
