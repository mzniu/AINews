import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.image_analysis import analyze_pack_images, production_analyze
from services.premium_video.turns import handle_text
from src.db.engine import Base
from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation, IngestedArticle, IngestionSource
from src.db.models.premium_video import PremiumVideoJob
import src.db.models.premium_video  # noqa: F401


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()


def _article(session) -> IngestedArticle:
    session.add(IngestionSource(id="src", slug="src", display_name="src", adapter_class="test"))
    session.flush()
    article = IngestedArticle(source_id="src", canonical_url="https://a", title="稿", content_text="没有数字")
    session.add(article)
    session.flush()
    return article


def _image(session, article, image_id) -> None:
    session.add(ArticleImage(
        id=image_id,
        article_id=article.id,
        original_url=f"https://img.example/{image_id}.png",
        local_path=f"{image_id}.png",
        download_status="ok",
    ))
    session.flush()


def _pack(article_id, images) -> dict:
    return {
        "articles": [{"id": article_id, "loaded": True, "text": "没有数字"}],
        "images": images,
    }


def test_missing_images_are_analyzed_and_stored(session):
    article = _article(session)
    _image(session, article, "chart")
    pack = _pack(article.id, [{"id": "chart", "article_id": article.id, "score": None, "description": ""}])
    calls = []

    def analyze(db, article_id, image_id):
        calls.append((article_id, image_id))
        db.add(ImageRelevanceEvaluation(
            article_id=article_id,
            source_type="article_image",
            source_id=image_id,
            original_url="https://img.example/chart.png",
            content_description="折线图",
            relevance_score=49,
        ))
        db.flush()

    summary = analyze_pack_images(session, pack, analyze=analyze)
    assert calls == [(article.id, "chart")]
    assert summary["analyzed"] == 1
    assert summary["reused"] == 0
    assert summary["failed"] == 0
    assert pack["images"][0]["description"] == "折线图"
    assert pack["images"][0]["score"] == 49
    stored = session.query(ImageRelevanceEvaluation).filter_by(source_id="chart").one()
    assert stored.content_description == "折线图"


def test_existing_evaluation_is_reused(session):
    article = _article(session)
    _image(session, article, "chart")
    session.add(ImageRelevanceEvaluation(
        article_id=article.id,
        source_type="article_image",
        source_id="chart",
        original_url="https://img.example/chart.png",
        content_description="已有说明",
        relevance_score=40,
    ))
    session.flush()
    pack = _pack(article.id, [{"id": "chart", "article_id": article.id, "score": None, "description": ""}])

    def analyze(_db, _article_id, _image_id):
        raise AssertionError("should reuse")

    summary = analyze_pack_images(session, pack, analyze=analyze)
    assert summary["reused"] == 1
    assert summary["analyzed"] == 0
    assert pack["images"][0]["description"] == "已有说明"


def test_failed_analysis_is_stored_and_not_retried(session):
    article = _article(session)
    _image(session, article, "blank")
    pack = _pack(article.id, [{"id": "blank", "article_id": article.id, "score": None, "description": ""}])

    def boom(_db, _article_id, _image_id):
        raise RuntimeError("视觉模型不可用")

    first = analyze_pack_images(session, pack, analyze=boom)
    assert first["failed"] == 1
    row = session.query(ImageRelevanceEvaluation).filter_by(source_id="blank").one()
    assert "视觉模型不可用" in (row.error_message or "")
    second = analyze_pack_images(session, pack, analyze=boom)
    assert second["analyzed"] == 0
    assert second["failed"] == 0
    assert second["reused"] == 1


def test_director_turn_analyzes_before_reading_materials(session):
    article = _article(session)
    _image(session, article, "chart")
    job = PremiumVideoJob(
        entry_article_id=article.id,
        stage="plan",
        status="active",
        plan_json="{}",
        materials_json=json.dumps(_pack(article.id, [{
            "id": "chart",
            "article_id": article.id,
            "score": None,
            "description": "",
        }]), ensure_ascii=False),
    )
    session.add(job)
    session.flush()

    def analyze(db, article_id, image_id):
        db.add(ImageRelevanceEvaluation(
            article_id=article_id,
            source_type="article_image",
            source_id=image_id,
            original_url="https://img.example/chart.png",
            content_description="折线图",
            relevance_score=49,
        ))
        db.flush()

    def runner(workspace):
        (workspace / "drafts" / "actions.json").write_text(
            json.dumps({"actions": [{"skill": "describe_images"}]}, ensure_ascii=False),
            encoding="utf-8",
        )

    message = handle_text(session, job, "先看懂这些配图", runner=runner, analyze=analyze)
    assert "已分析 1 张配图" in message.body
    described = json.loads(job.materials_json)["images"][0]["description"]
    assert described == "折线图"


def test_production_analyze_uses_the_existing_scorer(monkeypatch):
    calls = []

    def fake(_session, article_id, *, force, include_story_images, only_keys):
        calls.append((article_id, force, include_story_images, only_keys))

    monkeypatch.setattr("services.ingestion.image_score_service.score_article_images", fake)
    production_analyze(None, "art", "img")
    assert calls == [("art", True, False, [("article_image", "img")])]
