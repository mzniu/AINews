from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

from services.industry.constants import DEFAULT_INDUSTRY_ID
from src.db.engine import get_engine, get_session_factory, init_db
from src.db.models.ingestion import (
    ArticleImage,
    IngestedArticle,
    IngestionSource,
    Story,
    StoryArticle,
)
from src.db.models.publishing import PublishJob, PublisherAccount


def _load_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("article_batch_routes", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def article_client(tmp_path, monkeypatch):
    database = tmp_path / "article-batch.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{database.as_posix()}")
    init_db()

    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="batch-src",
            slug="batch-src",
            display_name="Batch source",
            adapter_class="aitnt_news",
            config_json="{}",
        )
    )
    account = PublisherAccount(
        id="batch-account",
        platform="douyin",
        nickname="Batch account",
        platform_uid="batch-uid",
        session_path="data/publish/sessions/batch.enc",
    )
    story = Story(id="batch-story", primary_article_id="batch-new")
    session.add_all([account, story])
    session.flush()

    now = datetime(2026, 12, 18, 9, 0, 0)
    articles = [
        IngestedArticle(
            id="batch-old",
            source_id="batch-src",
            canonical_url="https://example.test/old",
            title="Older article",
            summary="old summary",
            published_at=now - timedelta(days=1),
            created_at=now - timedelta(days=1),
            industry_id=DEFAULT_INDUSTRY_ID,
            story_id="batch-story",
            video_prep_status_json='{"steps": {}}',
        ),
        IngestedArticle(
            id="batch-new",
            source_id="batch-src",
            canonical_url="https://example.test/new",
            title="Newer article",
            summary="new summary",
            published_at=now,
            created_at=now,
            industry_id=DEFAULT_INDUSTRY_ID,
            story_id="batch-story",
            score_breakdown_json='{"final": {"viral_total": 88, "viral_grade": "A"}}',
            video_prep_status_json='{"steps": {}}',
        ),
        IngestedArticle(
            id="batch-no-images",
            source_id="batch-src",
            canonical_url="https://example.test/no-images",
            title="No images",
            published_at=None,
            created_at=now,
            industry_id=DEFAULT_INDUSTRY_ID,
            video_prep_status_json='{"steps": {}}',
        ),
    ]
    session.add_all(articles)
    session.flush()

    # A failed row is counted but cannot supply the cover. The earliest
    # eligible row wins. The empty path case preserves the legacy None result.
    session.add_all(
        [
            ArticleImage(
                id="batch-img-failed",
                article_id="batch-new",
                original_url="https://example.test/failed.jpg",
                local_path="/images/failed.jpg",
                sort_order=0,
                download_status="failed",
            ),
            ArticleImage(
                id="batch-img-first",
                article_id="batch-new",
                original_url="https://example.test/first.jpg",
                local_path="/images/first.jpg",
                sort_order=1,
                download_status="ok",
            ),
            ArticleImage(
                id="batch-img-next",
                article_id="batch-new",
                original_url="https://example.test/next.jpg",
                local_path="/images/next.jpg",
                sort_order=2,
                download_status="ok",
            ),
            ArticleImage(
                id="batch-img-empty",
                article_id="batch-old",
                original_url="https://example.test/empty.jpg",
                local_path="",
                sort_order=0,
                download_status="ok",
            ),
            ArticleImage(
                id="batch-img-after-empty",
                article_id="batch-old",
                original_url="https://example.test/after-empty.jpg",
                local_path="/images/after-empty.jpg",
                sort_order=1,
                download_status="ok",
            ),
        ]
    )
    session.add_all(
        [
            StoryArticle(
                story_id="batch-story",
                article_id=article.id,
                role="primary" if article.id == "batch-new" else "related",
                similarity_score=0.9,
            )
            for article in articles[:2]
        ]
    )
    session.add(
        PublishJob(
            id="batch-published-job",
            account_id="batch-account",
            video_path="data/videos/published.mp4",
            title="Published article",
            status="published",
            source_type="ingestion",
            source_id="batch-old",
        )
    )
    session.commit()
    session.close()

    app = FastAPI()
    app.include_router(_load_router())
    with TestClient(app) as client:
        yield client


def _capture_sql(engine, monkeypatch, mode: str, request_path: str):
    statements: list[str] = []

    def count_statement(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    monkeypatch.setenv("AINEWS_ARTICLE_BATCH_READS", mode)
    event.listen(engine, "before_cursor_execute", count_statement)
    try:
        response = request_path()
    finally:
        event.remove(engine, "before_cursor_execute", count_statement)
    assert response.status_code == 200, response.text
    return response.json(), len(statements)


def test_article_list_batch_response_matches_legacy_and_reduces_sql(
    article_client, monkeypatch
):
    engine = get_engine()
    legacy, _ = _capture_sql(
        engine,
        monkeypatch,
        "off",
        lambda: article_client.get("/api/ingestion/articles?limit=20"),
    )
    batch, sql_count = _capture_sql(
        engine,
        monkeypatch,
        "on",
        lambda: article_client.get("/api/ingestion/articles?limit=20"),
    )
    shadow, _ = _capture_sql(
        engine,
        monkeypatch,
        "shadow",
        lambda: article_client.get("/api/ingestion/articles?limit=20"),
    )

    assert batch == legacy
    assert shadow == legacy
    assert sql_count <= 6
    rows = {row["id"]: row for row in batch["articles"]}
    assert [row["id"] for row in batch["articles"]][:2] == ["batch-new", "batch-old"]
    assert rows["batch-new"]["image_count"] == 3
    assert rows["batch-new"]["cover_local_path"].endswith("/images/first.jpg")
    assert rows["batch-old"]["image_count"] == 2
    assert rows["batch-old"]["cover_local_path"] is None
    assert rows["batch-old"]["has_published"] is True
    assert rows["batch-no-images"]["image_count"] == 0
    assert rows["batch-new"]["viral_score_total"] == 88


def test_article_list_legacy_path_reads_story_primaries_in_one_query(
    article_client, monkeypatch
):
    now = datetime(2026, 12, 18, 12, 0, 0)
    with get_session_factory()() as session:
        stories = [
            Story(id=f"batch-extra-story-{index}", primary_article_id=f"batch-extra-{index}")
            for index in range(8)
        ]
        session.add_all(stories)
        session.flush()
        session.add_all(
            [
                IngestedArticle(
                    id=f"batch-extra-{index}",
                    source_id="batch-src",
                    canonical_url=f"https://example.test/extra/{index}",
                    title=f"Extra article {index}",
                    published_at=now - timedelta(minutes=index),
                    created_at=now - timedelta(minutes=index),
                    industry_id=DEFAULT_INDUSTRY_ID,
                    story_id=story.id,
                )
                for index, story in enumerate(stories)
            ]
        )
        session.commit()

    statements: list[str] = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    engine = get_engine()
    monkeypatch.setenv("AINEWS_ARTICLE_BATCH_READS", "off")
    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = article_client.get("/api/ingestion/articles?limit=100")
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert response.status_code == 200, response.text
    story_reads = [sql for sql in statements if "from stories" in sql.lower()]
    assert len(story_reads) == 1
    assert " IN (" in story_reads[0].upper()


@pytest.mark.parametrize(
    "path",
    [
        "/api/ingestion/stories/batch-story/articles",
        "/api/ingestion/articles/batch-new/related",
    ],
)
def test_story_and_related_batch_responses_match_legacy_and_use_bounded_sql(
    article_client, monkeypatch, path
):
    engine = get_engine()
    legacy, _ = _capture_sql(engine, monkeypatch, "off", lambda: article_client.get(path))
    batch, sql_count = _capture_sql(engine, monkeypatch, "on", lambda: article_client.get(path))
    shadow, _ = _capture_sql(
        engine, monkeypatch, "shadow", lambda: article_client.get(path)
    )

    assert batch == legacy
    assert shadow == legacy
    assert sql_count <= 9
    articles = batch["articles"]
    assert "batch-new" not in [row["id"] for row in articles] if path.endswith("/related") else True
