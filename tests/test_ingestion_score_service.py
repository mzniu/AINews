"""Tests for score service LLM grade adjustment."""
from datetime import datetime, timedelta

from services.ingestion.score_service import _apply_llm_adjustment


def test_llm_downgrades_overrated_article():
    cfg = {"grades": {"S": 85, "A": 70, "B": 55, "C": 40}}
    total, grade, adjusted = _apply_llm_adjustment(
        88.0,
        "S",
        {
            "adjusted_grade": "B",
            "adjusted_score": 62,
            "grade_adjust_reason": "旧闻翻炒",
        },
        cfg,
    )
    assert adjusted is True
    assert grade == "B"
    assert total == 62


def test_llm_keeps_rule_when_same_grade():
    cfg = {"grades": {"S": 85, "A": 70, "B": 55, "C": 40}}
    total, grade, adjusted = _apply_llm_adjustment(
        82.0,
        "A",
        {
            "adjusted_grade": "A",
            "adjusted_score": 82,
            "grade_adjust_reason": "维持规则评级",
        },
        cfg,
    )
    assert grade == "A"
    assert total == 82
    assert adjusted is False


def test_story_score_reward_uses_distinct_sources_and_actual_membership():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from services.ingestion.score_service import _story_source_count
    from src.db.engine import Base
    from src.db.models.ingestion import (
        IngestedArticle,
        IngestionSource,
        Story,
        StoryArticle,
    )

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    session.add_all(
        [
            IngestionSource(
                id=source_id,
                slug=source_id,
                display_name=source_id,
                adapter_class="test",
                config_json="{}",
            )
            for source_id in ("source-a", "source-b", "source-c")
        ]
    )
    story = Story(canonical_title="Shared event", article_count=99)
    articles = [
        IngestedArticle(
            id=article_id,
            source_id=source_id,
            canonical_url=f"https://example.test/{article_id}",
            title=article_id,
            story_id="story-source-count",
        )
        for article_id, source_id in (
            ("source-a-1", "source-a"),
            ("source-a-2", "source-a"),
            ("source-b-1", "source-b"),
            ("mislinked-source-c", "source-c"),
        )
    ]
    story.id = "story-source-count"
    story.primary_article_id = articles[0].id
    session.add_all([story, *articles])
    session.flush()
    session.add_all(
        StoryArticle(story_id=story.id, article_id=article.id, role="related", similarity_score=1.0)
        for article in articles
    )
    session.flush()
    articles[-1].story_id = "different-story"
    session.flush()

    assert _story_source_count(session, articles[0]) == 2
    orphan = IngestedArticle(
        id="story-id-without-link",
        source_id="source-a",
        canonical_url="https://example.test/unlinked",
        title="Unlinked member",
        story_id=story.id,
    )
    session.add(orphan)
    session.flush()
    assert _story_source_count(session, orphan) == 1

    session.close()
    engine.dispose()
