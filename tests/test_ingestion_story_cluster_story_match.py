"""Story-level clustering and embedding refine."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.ingestion.story_cluster import assign_article_to_story
from services.ingestion.story_cluster_config import load_story_cluster_config
from services.ingestion.story_cluster_scoring import evaluate_pair_match
from services.ingestion.story_cluster_story_match import (
    build_story_representative,
    evaluate_article_vs_story,
)
from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource, Story, StoryArticle


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add(
        IngestionSource(
            id="src1",
            slug="src1",
            display_name="Test",
            adapter_class="aitnt_news",
            config_json="{}",
        )
    )
    db.commit()
    yield db
    db.close()


def _article(
    session,
    *,
    title: str,
    summary: str = "",
    suffix: str = "1",
    industry_id: str = "tech/ai",
    published_at: datetime | None = None,
) -> IngestedArticle:
    row = IngestedArticle(
        source_id="src1",
        canonical_url=f"http://example.com/{suffix}",
        title=title,
        summary=summary,
        content_text=summary or title,
        industry_id=industry_id,
        published_at=published_at or datetime.utcnow(),
        status="fetched",
    )
    session.add(row)
    session.flush()
    return row


def test_build_story_representative_merges_member_titles(session):
    primary = _article(session, title="OpenAI 发布 GPT-5", suffix="p")
    member = _article(
        session,
        title="GPT-5来了：OpenAI多模态大模型正式发布",
        summary="行业关注",
        suffix="m",
    )
    story = Story(
        canonical_title=primary.title,
        topic_keywords_json=json.dumps(["OpenAI", "GPT-5"], ensure_ascii=False),
        primary_article_id=primary.id,
        article_count=2,
    )
    session.add(story)
    session.flush()
    rep = build_story_representative(story, [primary, member])
    assert "GPT-5" in rep.title
    assert "GPT-5来了" in rep.content_text or "多模态" in rep.content_text


@patch("services.ingestion.story_cluster_scoring.score_pair_rule", return_value=0.62)
@patch("services.ingestion.story_cluster_scoring.embedding_similarity")
def test_evaluate_pair_match_refine_boosts_gray_zone(mock_embed, _mock_rule, session):
    def _embed_side_effect(*_args, method=None, **_kwargs):
        return 0.92 if method == "local" else 0.58

    mock_embed.side_effect = _embed_side_effect
    left = _article(session, title="OpenAI 发布 GPT-5 多模态", suffix="a")
    right = _article(session, title="谷歌 Gemini 2 发布", suffix="b")
    cfg = load_story_cluster_config()
    cfg["title_threshold"] = 0.72
    cfg["gray_low"] = 0.52
    cfg["llm"] = {"enabled": False}
    cfg["embedding"] = {
        "enabled": True,
        "method": "hashing",
        "rule_weight": 0.55,
        "embedding_weight": 0.45,
        "refine": {
            "enabled": True,
            "method": "local",
            "blended_low": 0.45,
            "blended_high": 0.85,
            "rule_weight": 0.4,
            "embedding_weight": 0.6,
        },
    }
    result = evaluate_pair_match(left, right, config=cfg)
    assert any(call.kwargs.get("method") == "local" for call in mock_embed.call_args_list)
    assert "local" in result.cluster_method
    assert result.blended_score >= 0.72
    assert result.should_match is True


def test_story_level_match_links_via_related_member(session):
    now = datetime.utcnow()
    cfg = load_story_cluster_config()
    cfg["llm"] = {"enabled": False}
    cfg["embedding"] = {"enabled": False}
    cfg["title_threshold"] = 0.68
    cfg["gray_low"] = 0.45

    primary = _article(
        session,
        title="科技早报：多家公司动态一览",
        summary="汇总",
        suffix="primary",
        published_at=now - timedelta(hours=2),
    )
    related = _article(
        session,
        title="OpenAI 发布 GPT-5 旅游行业应用",
        summary="OpenAI GPT-5 旅游",
        suffix="related",
        published_at=now - timedelta(hours=1),
    )
    story = Story(
        canonical_title=related.title,
        topic_keywords_json=json.dumps(["OpenAI", "GPT-5"], ensure_ascii=False),
        primary_article_id=primary.id,
        article_count=2,
    )
    session.add(story)
    session.flush()
    primary.story_id = story.id
    related.story_id = story.id
    session.add(
        StoryArticle(story_id=story.id, article_id=primary.id, role="primary", similarity_score=1.0)
    )
    session.add(
        StoryArticle(story_id=story.id, article_id=related.id, role="related", similarity_score=0.9)
    )
    session.commit()

    newcomer = _article(
        session,
        title="OpenAI发布GPT-5旅游行业应用详解",
        summary="OpenAI GPT-5 旅游",
        suffix="new",
        published_at=now,
    )
    story_row = session.get(Story, story.id)
    members = [primary, related]
    result = evaluate_article_vs_story(newcomer, story_row, members, config=cfg)
    assert result.should_match is True

    story_id = assign_article_to_story(session, newcomer, config=cfg)
    session.commit()
    assert story_id == story.id
