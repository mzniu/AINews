"""Delete article images (DB + disk)."""
from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.db.engine as engine_mod
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation, IngestedArticle, IngestionSource


def _reset_db_engine() -> None:
    engine_mod._engine = None
    engine_mod._SessionLocal = None


def _load_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_del", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def delete_client(tmp_path, monkeypatch):
    db_path = tmp_path / "del.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    img_path = data_dir / "ingested" / "shot.jpg"
    img_path.parent.mkdir(parents=True)
    img_path.write_bytes(b"jpeg-bytes")
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    _reset_db_engine()
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop")
    )
    session.flush()
    session.add(
        IngestedArticle(
            id="art1",
            source_id="src",
            canonical_url="https://example.com/a",
            title="Article",
            industry_id="tech/ai",
            selected_images_json='[{"source_type":"article_image","source_id":"img1"}]',
        )
    )
    session.add(
        ArticleImage(
            id="img1",
            article_id="art1",
            original_url="https://cdn.example/shot.jpg",
            local_path="data/ingested/shot.jpg",
            download_status="ok",
            sort_order=1,
        )
    )
    session.flush()
    session.add(
        ImageRelevanceEvaluation(
            id="ev1",
            article_id="art1",
            source_type="article_image",
            source_id="img1",
            original_url="https://cdn.example/shot.jpg",
            local_path="data/ingested/shot.jpg",
            relevance_score=80.0,
            relevance_grade="A",
            scored_at=datetime.utcnow(),
        )
    )
    session.commit()
    session.close()

    app = FastAPI()
    app.include_router(_load_router())
    client = TestClient(app)
    client.img_path = img_path
    return client


def test_delete_article_image_api(delete_client):
    assert delete_client.img_path.is_file()
    resp = delete_client.delete("/api/ingestion/article-images/img1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["deleted_evaluations"] == 1
    assert not delete_client.img_path.is_file()

    session = get_session_factory()()
    assert session.get(ArticleImage, "img1") is None
    assert session.get(ImageRelevanceEvaluation, "ev1") is None
    article = session.get(IngestedArticle, "art1")
    assert article.selected_images_json == "[]"
    session.close()


def test_delete_article_image_not_found(delete_client):
    resp = delete_client.delete("/api/ingestion/article-images/missing")
    assert resp.status_code == 404


def test_delete_keeps_file_while_another_row_resolves_to_it(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    shot = data_dir / "ingested" / "shot.jpg"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"shared-bytes")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{tmp_path / 'del.db'}")
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    _reset_db_engine()
    init_db()
    session = get_session_factory()()
    session.add(IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop"))
    session.flush()
    session.add(IngestedArticle(id="art1", source_id="src", canonical_url="https://example.com/a", title="A"))
    session.add(IngestedArticle(id="art2", source_id="src", canonical_url="https://example.com/b", title="B"))
    session.add(
        ArticleImage(
            id="img1",
            article_id="art1",
            original_url="https://cdn.example/shot.jpg",
            local_path="data/ingested/shot.jpg",
            download_status="ok",
        )
    )
    session.add(
        ArticleImage(
            id="img2",
            article_id="art2",
            original_url="https://cdn.example/shot.jpg",
            local_path="/data/ingested/shot.jpg",
            download_status="ok",
        )
    )
    session.commit()
    from services.ingestion.article_image_delete import delete_article_image

    delete_article_image(session, "img1")
    assert shot.is_file()
    session2 = get_session_factory()()
    delete_article_image(session2, "img2")
    assert not shot.is_file()
