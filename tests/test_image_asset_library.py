"""配图素材库 API 与导航入口。"""
from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event

import src.db.engine as engine_mod
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle, IngestionSource


def _reset_db_engine() -> None:
    engine_mod._engine = None
    engine_mod._SessionLocal = None


def _load_ingestion_module():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_assets", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _load_ingestion_router():
    return _load_ingestion_module().router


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
    module = _load_ingestion_module()
    app.include_router(module.router)
    client = TestClient(app)
    client.ingestion_module = module
    return client


def test_image_assets_summary_scoped_to_active_industry(asset_client):
    resp = asset_client.get("/api/ingestion/image-assets/summary")
    assert resp.status_code == 200
    summary = resp.json()["summary"]
    assert summary["total_evaluated"] == 2
    assert summary["articles_with_evals"] == 1
    assert summary["by_grade"]["A"] == 1
    assert summary["by_grade"]["D"] == 1


def test_image_asset_summary_counts_null_and_question_mark_grades(asset_client):
    session = get_session_factory()()
    session.add_all(
        [
            ImageRelevanceEvaluation(
                id="ev-null-grade",
                article_id="art-chip",
                source_type="article_image",
                source_id="img-null-grade",
                original_url="https://cdn.example/null-grade.jpg",
                relevance_score=1,
                relevance_grade=None,
                scorer_version="1.0",
            ),
            ImageRelevanceEvaluation(
                id="ev-question-grade",
                article_id="art-chip",
                source_type="article_image",
                source_id="img-question-grade",
                original_url="https://cdn.example/question-grade.jpg",
                relevance_score=1,
                relevance_grade="?",
                scorer_version="1.0",
            ),
        ]
    )
    session.commit()
    session.close()

    response = asset_client.get("/api/ingestion/image-assets/summary")

    assert response.status_code == 200
    summary = response.json()["summary"]
    assert summary["total_evaluated"] == 4
    assert summary["by_grade"]["?"] == 1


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


def test_default_image_asset_list_reuses_summary_for_total(asset_client):
    engine = engine_mod.get_engine()
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = asset_client.get("/api/ingestion/image-assets")
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == payload["summary"]["total_evaluated"] == 2
    assert payload["summary"]["articles_with_evals"] == 1
    assert len(statements) == 3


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


def test_image_preview_shows_unique_eval_id():
    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "image_asset_library.js").read_text(
        encoding="utf-8"
    )
    assert "配图 ID" in js
    assert "data-copy-id" in js
    assert "img.id" in js
    assert "renderIdRow" in js
    assert js.index("function renderSpreadEvalBody") < js.index("${renderIdRow(img)}")


def test_image_asset_library_has_rescore_button():
    js = (Path(__file__).resolve().parents[1] / "static" / "js" / "image_asset_library.js").read_text(
        encoding="utf-8"
    )
    html = (Path(__file__).resolve().parents[1] / "static" / "image_asset_library.html").read_text(
        encoding="utf-8"
    )
    assert "重新评估" in js
    assert "/image-assets/" in js and "/rescore" in js
    assert "imagePreviewRescoreBtn" in html


def test_rescore_image_asset_keeps_eval_id(asset_client, monkeypatch):
    captured = {}

    def fake_score(db, article_id, *, force=False, include_story_images=True, only_keys=None):
        import json as json_mod

        captured["article_id"] = article_id
        captured["force"] = force
        captured["only_keys"] = only_keys
        ev = db.get(ImageRelevanceEvaluation, "ev-a")
        ev.relevance_score = 91.0
        ev.relevance_grade = "A"
        ev.scorer_version = "2.0"
        ev.verdict = "rescored"
        ev.breakdown_json = json_mod.dumps(
            {
                "schema": "spread-eval-v1",
                "spread_score": 88,
                "frame_verdict": "readable",
                "intended_message": "芯片机柜主体",
            },
            ensure_ascii=False,
        )
        db.commit()
        return {
            "success": True,
            "article_id": article_id,
            "scored_count": 1,
            "skipped_count": 0,
            "vl_calls": 1,
            "duration_ms": 12,
            "scorer_version": "2.0",
        }

    monkeypatch.setattr(asset_client.ingestion_module, "score_article_images", fake_score)
    resp = asset_client.post("/api/ingestion/image-assets/ev-a/rescore")
    assert resp.status_code == 200
    body = resp.json()
    assert captured["article_id"] == "art-chip"
    assert captured["force"] is True
    assert captured["only_keys"] == [("article_image", "img1")]
    assert body["item"]["id"] == "ev-a"
    assert body["item"]["spread_score"] == 88
    assert body["item"]["frame_verdict"] == "readable"
    assert body["scorer_version"] == "2.0"

    missing = asset_client.post("/api/ingestion/image-assets/missing-eval/rescore")
    assert missing.status_code == 404


def test_browse_min_score_still_hides_fixable_below_floor(asset_client):
    from datetime import datetime

    from src.db.engine import get_session_factory
    from src.db.models.ingestion import ImageRelevanceEvaluation

    session = get_session_factory()()
    session.add(
        ImageRelevanceEvaluation(
            id="ev-fixable-low",
            article_id="art-chip",
            source_type="article_image",
            source_id="img-fixable",
            original_url="https://cdn.example/fixable.jpg",
            relevance_score=40,
            relevance_grade="A",
            breakdown_json='{"frame_verdict":"fixable"}',
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    session.commit()
    session.close()
    resp = asset_client.get(
        "/api/ingestion/image-assets",
        params={"q": "芯片", "min_score": 60, "sort": "score_desc"},
    )
    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()["items"]}
    assert "ev-fixable-low" not in ids


def test_vector_browse_does_not_pass_verdict_gate(monkeypatch):
    from services.ingestion.image_search.list_assets import list_assets_by_vector

    captured: dict = {}

    def fake_knn(*args, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(
        "services.ingestion.image_search.list_assets.get_image_search_capability",
        lambda: "pgvector",
    )
    monkeypatch.setattr(
        "services.ingestion.image_search.list_assets.embed_query",
        lambda _text: [0.1],
    )
    monkeypatch.setattr(
        "services.ingestion.image_search.list_assets.knn_image_evaluations",
        fake_knn,
    )
    list_assets_by_vector(
        object(),
        "芯片",
        industry_id="tech/ai",
        grade="A",
        article_id=None,
        min_score=60,
        limit=10,
    )
    assert "admit_by_verdict" not in captured
