"""The event classifier must never alter ingest behavior in shadow mode."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from services.ingestion.story_cluster_config import load_story_cluster_config
from services.ingestion.story_cluster_scoring import PairMatchResult
from services.ingestion.story_cluster import assign_article_to_story
from src.db.engine import Base
from src.db.models.ingestion import (
    IngestedArticle,
    IngestionSource,
    Story,
    StoryArticle,
    StoryClusterCorrection,
    StoryClusterDecision,
    StoryClusterFeedback,
)


def _setup_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    session.add(
        IngestionSource(
            id="event-test",
            slug="event-test",
            display_name="Event test",
            adapter_class="aitnt_news",
            config_json="{}",
        )
    )
    session.commit()
    return session


def _article(session, title: str, suffix: str):
    article = IngestedArticle(
        source_id="event-test",
        canonical_url=f"https://example.test/{suffix}",
        title=title,
        summary=title,
        content_text=title,
        keywords_json="[]",
        published_at=datetime(2026, 12, 19, 8),
        status="fetched",
    )
    session.add(article)
    session.flush()
    return article


def _legacy_match(*_args, **_kwargs):
    return PairMatchResult(
        should_match=True,
        final_score=0.99,
        rule_score=0.99,
        embedding_score=0.99,
        blended_score=0.99,
        cluster_method="test",
    )


def test_shadow_records_decision_and_preserves_legacy_story(monkeypatch):
    from services.ingestion import story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    anchor = _article(session, "OpenAI发布GPT-5模型", "anchor")
    first_story = assign_article_to_story(session, anchor)
    session.commit()
    incoming = _article(session, "OpenAI发布GPT-5模型", "incoming")

    result_story = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config({"event_match": {"mode": "shadow"}}),
    )
    session.commit()

    assert result_story == first_story
    assert session.query(Story).count() == 1
    decision = session.query(StoryClusterDecision).one()
    assert decision.legacy_should_match is True
    assert decision.event_label == "same_event", decision.evidence_json
    assert decision.mode == "shadow"


def test_enforce_mode_blocks_same_company_different_event(monkeypatch):
    from services.ingestion import story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    anchor = _article(session, "OpenAI发布GPT-5模型", "anchor")
    first_story = assign_article_to_story(session, anchor)
    session.commit()
    incoming = _article(session, "OpenAI宣布裁员，调整产品团队", "incoming")

    result_story = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config({"event_match": {"mode": "enforce"}}),
    )
    session.commit()

    assert result_story != first_story
    assert session.query(Story).count() == 2


def test_shadow_write_failure_does_not_abort_legacy_assignment(monkeypatch):
    from services.ingestion import story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    anchor = _article(session, "OpenAI发布GPT-5模型", "anchor")
    first_story = assign_article_to_story(session, anchor)
    session.commit()
    session.execute(text("DROP TABLE story_cluster_decisions"))
    incoming = _article(session, "OpenAI发布GPT-5模型", "incoming")

    result_story = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config({"event_match": {"mode": "shadow"}}),
    )
    session.commit()

    assert result_story == first_story
    assert session.query(Story).count() == 1


def test_shadow_classifier_failure_does_not_abort_legacy_assignment(monkeypatch):
    from services.ingestion import story_cluster_event, story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    anchor = _article(session, "OpenAI发布GPT-5模型", "classifier-error-anchor")
    first_story = assign_article_to_story(session, anchor)
    session.commit()
    incoming = _article(session, "OpenAI发布GPT-5模型", "classifier-error-incoming")

    def fail_classifier(*_args, **_kwargs):
        raise RuntimeError("simulated event classifier failure")

    monkeypatch.setattr(story_cluster_event, "classify_event_pair", fail_classifier)
    result_story = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config({"event_match": {"mode": "shadow"}}),
    )
    session.commit()

    assert result_story == first_story
    assert session.query(Story).count() == 1
    assert session.query(StoryClusterDecision).count() == 0


def test_event_mode_enforce_checks_story_anchor_against_edge_member(monkeypatch):
    from services.ingestion import story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    anchor = _article(session, "OpenAI发布GPT-5模型", "anchor")
    first_story = assign_article_to_story(session, anchor)
    session.commit()
    bridge = _article(session, "OpenAI发布GPT-5模型详细评测", "bridge")
    assert assign_article_to_story(session, bridge) == first_story
    session.commit()
    incoming = _article(session, "OpenAI宣布裁员，调整产品团队", "incoming")

    result_story = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config({"event_match": {"mode": "enforce"}}),
    )
    session.commit()

    assert result_story != first_story
    assert session.query(Story).count() == 2


def test_event_mode_enforce_rejects_a_tied_best_story(monkeypatch):
    from services.ingestion import story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    anchors = [_article(session, "OpenAI发布GPT-5.2模型", f"tie-{i}") for i in range(2)]
    for anchor in anchors:
        story = Story(canonical_title=anchor.title, primary_article_id=anchor.id, article_count=1)
        session.add(story)
        session.flush()
        anchor.story_id = story.id
        session.add(
            StoryArticle(
                story_id=story.id,
                article_id=anchor.id,
                role="primary",
                similarity_score=1.0,
            )
        )
    session.commit()
    incoming = _article(session, "OpenAI发布GPT-5.2模型", "tie-incoming")

    story_id = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config({"event_match": {"mode": "enforce"}}),
    )
    session.commit()

    assert story_id not in {anchor.story_id for anchor in anchors}
    assert session.query(Story).count() == 3


def test_manual_split_feedback_blocks_automatic_remerge_to_source_story(monkeypatch):
    from services.ingestion import story_cluster_scoring

    session = _setup_session()
    monkeypatch.setattr(story_cluster_scoring, "evaluate_pair_match", _legacy_match)
    separated = _article(session, "OpenAI发布GPT-5模型", "manual-separated")
    source_member = _article(session, "OpenAI发布GPT-5模型", "manual-source-member")
    incoming = _article(session, "OpenAI发布GPT-5模型", "manual-incoming")
    separated_story = Story(
        canonical_title=separated.title,
        primary_article_id=separated.id,
        article_count=1,
    )
    source_story = Story(
        canonical_title=source_member.title,
        primary_article_id=source_member.id,
        article_count=1,
    )
    correction = StoryClusterCorrection(
        id="manual-separation-correction",
        action="split",
        before_state_json="{}",
    )
    session.add_all([separated_story, source_story, correction])
    session.flush()
    separated.story_id = separated_story.id
    source_member.story_id = source_story.id
    session.add_all(
        [
            StoryArticle(
                story_id=separated_story.id,
                article_id=separated.id,
                role="primary",
                similarity_score=1.0,
            ),
            StoryArticle(
                story_id=source_story.id,
                article_id=source_member.id,
                role="primary",
                similarity_score=1.0,
            ),
            StoryClusterFeedback(
                correction_id=correction.id,
                separated_article_id=separated.id,
                story_id=source_story.id,
                active=True,
            ),
        ]
    )
    session.commit()

    result_story_id = assign_article_to_story(
        session,
        incoming,
        config=load_story_cluster_config(
            {"story_match": {"enabled": False}, "event_match": {"mode": "off"}}
        ),
    )
    session.commit()

    assert result_story_id == separated_story.id
    assert incoming.story_id == separated_story.id
