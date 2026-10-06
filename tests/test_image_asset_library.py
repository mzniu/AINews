"""配图素材库 API 与导航入口。"""
from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.db.engine as engine_mod
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle, IngestionSource


def _reset_db_engine() -> None:
    engine_mod._engine = None
    engine_mod._SessionLocal = None


def _load_ingestion_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_assets", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def asset_client(tmp_path, monkeypatch):
    db_path = tmp_path / "image_assets.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.delenv("AINEWS_ACTIVE_INDUSTRY_ID", raising=False)
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    _reset_db_engine()
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="src",
            slug="src",
            display_name="Test",
            adapter_class="noop",
        )
    )
    session.flush()
    session.add(
        IngestedArticle(
            id="art-chip",
            source_id="src",
            canonical_url="https://example.com/chip",
            title="AI 芯片突破",
            industry_id="tech/ai",
        )
    )
    session.add(
        IngestedArticle(
            id="art-other",
            source_id="src",
            canonical_url="https://example.com/other",
            title="宏观周报",
            industry_id="finance/macro",
        )
    )
    session.flush()
    session.add_all(
        [
            ImageRelevanceEvaluation(
                id="ev-a",
                article_id="art-chip",
                source_type="article_image",
                source_id="img1",
                original_url="https://cdn.example/a.jpg",
                local_path="data/ingested/a.jpg",
                relevance_score=88.0,
                relevance_grade="A",
                relevance_rank=1,
                content_description="数据中心 GPU 机柜",
                verdict="适合主画面",
                scorer_version="1.0",
                scored_at=datetime.utcnow(),
            ),
            ImageRelevanceEvaluation(
                id="ev-d",
                article_id="art-chip",
                source_type="article_image",
                source_id="img2",
                original_url="https://cdn.example/b.jpg",
                relevance_score=42.0,
                relevance_grade="D",
                relevance_rank=2,
                caption="装饰分隔线",
                scorer_version="1.0",
                scored_at=datetime.utcnow(),
            ),
            ImageRelevanceEvaluation(
                id="ev-fin",
                article_id="art-other",
                source_type="article_image",
                source_id="img3",
                original_url="https://cdn.example/c.jpg",
                relevance_score=70.0,
                relevance_grade="B",
                relevance_rank=1,
                content_description="股市走势",
                scorer_version="1.0",
                scored_at=datetime.utcnow(),
            ),
        ]
    )
    session.commit()
    session.close()
    app = FastAPI()
    app.include_router(_load_ingestion_router())
    return TestClient(app)


def test_image_assets_summary_scoped_to_active_industry(asset_client):
    resp = asset_client.get("/api/ingestion/image-assets/summary")
    assert resp.status_code == 200
    summary = resp.json()["summary"]
    assert summary["total_evaluated"] == 2
    assert summary["articles_with_evals"] == 1
    assert summary["by_grade"]["A"] == 1
    assert summary["by_grade"]["D"] == 1


def test_list_image_assets_search_and_grade(asset_client):
    resp = asset_client.get("/api/ingestion/image-assets", params={"q": "GPU"})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload.get("search_mode") == "keyword"
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == "ev-a"
    assert "GPU" in (payload["items"][0]["content_description"] or "")

    resp2 = asset_client.get("/api/ingestion/image-assets", params={"grade": "D"})
    assert resp2.status_code == 200
    assert resp2.json()["total"] == 1
    assert resp2.json()["items"][0]["relevance_grade"] == "D"


def test_similarity_sort_rejects_pagination(asset_client):
    resp = asset_client.get(
        "/api/ingestion/image-assets",
        params={"q": "芯片", "sort": "similarity_desc", "offset": 10},
    )
    assert resp.status_code == 400


def test_nav_includes_image_asset_library():
    nav_js = (Path(__file__).resolve().parents[1] / "static" / "js" / "shared" / "app_nav.js").read_text(
        encoding="utf-8"
    )
    assert "/image-asset-library" in nav_js
    assert "配图素材库" in nav_js


def test_image_asset_library_page_exists():
    html = (Path(__file__).resolve().parents[1] / "static" / "image_asset_library.html").read_text(
        encoding="utf-8"
    )
    assert "配图素材库" in html
    assert "image_asset_library.js" in html
