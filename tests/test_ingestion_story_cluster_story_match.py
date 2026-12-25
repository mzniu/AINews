"""Story-level clustering and embedding refine."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from services.ingestion import story_cluster_story_match
from services.ingestion.story_cluster import assign_article_to_story, find_best_story_match
from services.ingestion.story_cluster_config import load_story_cluster_config
from services.ingestion.story_cluster_scoring import evaluate_pair_match
from services.ingestion.story_cluster_story_match import (
    build_story_representative,
    evaluate_article_vs_story,
    load_story_data,
    load_story_members,
)
from src.db.engine import Base
from src.db.models.ingestion import (
    ArticleImage,
    IngestedArticle,
    IngestionSource,
    Story,
    StoryArticle,
    StoryAsset,
)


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


def test_assigning_story_with_autoflush_disabled_includes_new_member_assets(session, monkeypatch):
    from services.ingestion import story_cluster
    from services.ingestion.story_cluster import ClusterMatch

    existing = _article(session, title="OpenAI 发布 GPT-5.2", suffix="autoflush-existing")
    story = Story(
        canonical_title=existing.title,
        primary_article_id=existing.id,
        article_count=1,
        topic_keywords_json="[]",
    )
    session.add(story)
    session.flush()
    existing.story_id = story.id
    session.add(
        StoryArticle(story_id=story.id, article_id=existing.id, role="primary")
    )
    session.commit()

    no_autoflush = sessionmaker(bind=session.bind, autoflush=False)()
    newcomer = _article(
        no_autoflush,
        title="OpenAI 发布 GPT-5.2，新增多模态能力",
        suffix="autoflush-new",
    )
    newcomer.score_total = 5
    no_autoflush.add(
        ArticleImage(
            article_id=newcomer.id,
            original_url="https://example.test/new-member.png",
            download_status="ok",
            sort_order=0,
        )
    )
    monkeypatch.setattr(
        story_cluster,
        "find_best_story_match",
        lambda *_args, **_kwargs: ClusterMatch(
            story_id=story.id,
            score=0.95,
            article_id=existing.id,
        ),
    )

    assigned_story_id = assign_article_to_story(
        no_autoflush,
        newcomer,
        config={"event_match": {"mode": "off"}},
    )
    no_autoflush.flush()

    assert assigned_story_id == story.id
    assert no_autoflush.query(StoryArticle).filter_by(
        story_id=story.id,
        article_id=newcomer.id,
    ).count() == 1
    assert no_autoflush.get(Story, story.id).primary_article_id == newcomer.id
    assert no_autoflush.query(StoryAsset).filter_by(
        story_id=story.id,
        source_article_id=newcomer.id,
    ).count() == 1
    no_autoflush.close()


def test_new_story_assignment_flushes_membership_before_building_assets(session):
    from services.ingestion.story_cluster import _assign_story_write

    no_autoflush = sessionmaker(bind=session.bind, autoflush=False)()
    article = _article(no_autoflush, title="新事件发布", suffix="autoflush-orphan")
    no_autoflush.add(
        ArticleImage(
            article_id=article.id,
            original_url="https://example.test/orphan-member.png",
            download_status="ok",
            sort_order=0,
        )
    )

    story_id = _assign_story_write(no_autoflush, article, None)
    no_autoflush.flush()

    assert no_autoflush.query(StoryArticle).filter_by(
        story_id=story_id,
        article_id=article.id,
    ).count() == 1
    assert no_autoflush.query(StoryAsset).filter_by(
        story_id=story_id,
        source_article_id=article.id,
    ).count() == 1
    no_autoflush.close()


def test_orphan_story_promotion_flushes_membership_before_building_assets(session):
    from services.ingestion.story_cluster import _ensure_orphan_story

    no_autoflush = sessionmaker(bind=session.bind, autoflush=False)()
    orphan = _article(
        no_autoflush,
        title="待提升的独立新闻事件",
        suffix="autoflush-promoted-orphan",
    )
    no_autoflush.add(
        ArticleImage(
            article_id=orphan.id,
            original_url="https://example.test/promoted-orphan.png",
            download_status="ok",
            sort_order=0,
        )
    )

    story_id = _ensure_orphan_story(no_autoflush, orphan, score=0.91)
    no_autoflush.flush()

    assert no_autoflush.query(StoryAsset).filter_by(
        story_id=story_id,
        source_article_id=orphan.id,
    ).count() == 1
    no_autoflush.close()


def test_story_candidate_window_uses_configured_hours_when_no_explicit_override(
    session, monkeypatch
):
    from services.ingestion.story_cluster_scoring import PairMatchResult

    now = datetime.utcnow()
    existing = _article(
        session,
        title="OpenAI发布GPT-5.2模型",
        suffix="configured-window-existing",
        published_at=now - timedelta(hours=84),
    )
    story = Story(
        canonical_title=existing.title,
        primary_article_id=existing.id,
        article_count=1,
        topic_keywords_json="[]",
    )
    session.add(story)
    session.flush()
    existing.story_id = story.id
    session.add(
        StoryArticle(story_id=story.id, article_id=existing.id, role="primary")
    )
    newcomer = _article(
        session,
        title="OpenAI发布GPT-5.2模型",
        suffix="configured-window-new",
        published_at=now,
    )
    monkeypatch.setattr(
        "services.ingestion.story_cluster_scoring.evaluate_pair_match",
        lambda *_args, **_kwargs: PairMatchResult(
            should_match=True,
            final_score=0.95,
            rule_score=0.95,
            embedding_score=0.0,
            blended_score=0.95,
            cluster_method="rule",
        ),
    )
    config = {
        "hours_window": 96,
        "story_match": {"enabled": False},
        "embedding": {"enabled": False},
        "llm": {"enabled": False},
        "event_match": {"mode": "off"},
    }

    match = find_best_story_match(session, newcomer, config=config)

    assert match is not None
    assert match.story_id == story.id


@pytest.mark.parametrize("primary_article_id", [None, "missing-primary-article"])
def test_enforce_mode_requires_a_real_story_primary_member(
    session, monkeypatch, primary_article_id
):
    from services.ingestion.story_cluster_scoring import PairMatchResult

    existing = _article(
        session,
        title="OpenAI发布GPT-5.2模型",
        suffix=f"missing-primary-existing-{primary_article_id}",
    )
    story = Story(
        canonical_title=existing.title,
        primary_article_id=primary_article_id,
        article_count=1,
        topic_keywords_json="[]",
    )
    session.add(story)
    session.flush()
    existing.story_id = story.id
    session.add(
        StoryArticle(story_id=story.id, article_id=existing.id, role="primary")
    )
    newcomer = _article(
        session,
        title="OpenAI发布GPT-5.2模型",
        suffix=f"missing-primary-new-{primary_article_id}",
    )
    monkeypatch.setattr(
        "services.ingestion.story_cluster_scoring.evaluate_pair_match",
        lambda *_args, **_kwargs: PairMatchResult(
            should_match=True,
            final_score=0.95,
            rule_score=0.95,
            embedding_score=0.0,
            blended_score=0.95,
            cluster_method="rule",
        ),
    )

    match = find_best_story_match(
        session,
        newcomer,
        config={
            "hours_window": 72,
            "title_threshold": 0.5,
            "story_match": {"enabled": False},
            "embedding": {"enabled": False},
            "llm": {"enabled": False},
            "event_match": {"mode": "enforce"},
        },
    )

    assert match is None


def test_enforce_mode_isolates_story_anchor_classifier_failures(session, monkeypatch):
    from services.ingestion.story_cluster_scoring import PairMatchResult

    existing = _article(
        session,
        title="OpenAI发布GPT-5.2模型",
        suffix="anchor-classifier-existing",
    )
    story = Story(
        canonical_title=existing.title,
        primary_article_id=existing.id,
        article_count=1,
        topic_keywords_json="[]",
    )
    session.add(story)
    session.flush()
    existing.story_id = story.id
    session.add(
        StoryArticle(story_id=story.id, article_id=existing.id, role="primary")
    )
    newcomer = _article(
        session,
        title="OpenAI发布GPT-5.2模型",
        suffix="anchor-classifier-new",
    )
    monkeypatch.setattr(
        "services.ingestion.story_cluster_scoring.evaluate_pair_match",
        lambda *_args, **_kwargs: PairMatchResult(
            should_match=True,
            final_score=0.95,
            rule_score=0.95,
            embedding_score=0.0,
            blended_score=0.95,
            cluster_method="rule",
        ),
    )
    monkeypatch.setattr(
        "services.ingestion.story_cluster_event.classify_event_pair",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline classifier")),
    )

    match = find_best_story_match(
        session,
        newcomer,
        config={
            "hours_window": 72,
            "title_threshold": 0.5,
            "story_match": {"enabled": True, "max_members": 5},
            "embedding": {"enabled": False},
            "llm": {"enabled": False},
            "event_match": {"mode": "enforce"},
        },
    )

    assert match is None
    assert session.is_active


def test_enforce_mode_does_not_use_an_orphan_candidate_to_bypass_story_ambiguity(
    session, monkeypatch
):
    from services.ingestion.story_cluster_scoring import PairMatchResult

    now = datetime.utcnow()
    title = "OpenAI发布GPT-5.2模型"
    story_rows = []
    for index in range(2):
        member = _article(
            session,
            title=title,
            suffix=f"ambiguous-member-{index}",
            published_at=now - timedelta(hours=index + 1),
        )
        story = Story(
            canonical_title=title,
            primary_article_id=member.id,
            article_count=1,
            topic_keywords_json="[]",
        )
        session.add(story)
        session.flush()
        member.story_id = story.id
        session.add(
            StoryArticle(story_id=story.id, article_id=member.id, role="primary")
        )
        story_rows.append((story, member))
    orphan = _article(
        session,
        title=title,
        suffix="ambiguous-orphan",
        published_at=now - timedelta(hours=3),
    )
    newcomer = _article(
        session,
        title=title,
        suffix="ambiguous-new",
        published_at=now,
    )

    def score_pair(_article, other, **_kwargs):
        score = 0.95 if other.id == orphan.id else 0.9
        return PairMatchResult(
            should_match=True,
            final_score=score,
            rule_score=score,
            embedding_score=0.0,
            blended_score=score,
            cluster_method="rule",
        )

    monkeypatch.setattr(
        "services.ingestion.story_cluster_scoring.evaluate_pair_match",
        score_pair,
    )

    match = find_best_story_match(
        session,
        newcomer,
        config={
            "hours_window": 72,
            "title_threshold": 0.5,
            "story_match": {"enabled": False, "match_margin": 0.0},
            "embedding": {"enabled": False},
            "llm": {"enabled": False},
            "event_match": {"mode": "enforce"},
        },
    )

    assert match is None
    assert orphan.story_id is None


@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
def test_batched_story_members_match_legacy_order_and_limit(session, monkeypatch, mode):
    primary = _article(session, title="Primary", suffix="batch-primary")
    high = _article(session, title="High score", suffix="batch-high")
    second = _article(session, title="Second", suffix="batch-second")
    omitted = _article(session, title="Omitted", suffix="batch-omitted")
    fallback_primary = _article(session, title="Fallback primary", suffix="batch-fallback")
    fallback_related = _article(session, title="Fallback related", suffix="batch-fallback-related")

    story_with_primary = Story(
        canonical_title="Primary story",
        primary_article_id=primary.id,
        topic_keywords_json="[]",
    )
    story_without_primary = Story(
        canonical_title="Story without primary",
        topic_keywords_json="[]",
    )
    session.add_all([story_with_primary, story_without_primary])
    session.flush()
    session.add_all(
        [
            StoryArticle(story_id=story_with_primary.id, article_id=second.id, similarity_score=0.8),
            StoryArticle(story_id=story_with_primary.id, article_id=high.id, similarity_score=0.95),
            # The legacy loader caps IDs before fetching rows. This missing
            # first link therefore consumes a slot and must not be backfilled.
            StoryArticle(story_id=story_with_primary.id, article_id="missing-article", similarity_score=1.0),
            StoryArticle(story_id=story_with_primary.id, article_id=omitted.id, similarity_score=0.7),
            StoryArticle(story_id=story_without_primary.id, article_id=fallback_primary.id, similarity_score=0.8),
            StoryArticle(story_id=story_without_primary.id, article_id=fallback_related.id, similarity_score=0.7),
        ]
    )
    session.commit()

    story_ids = [story_with_primary.id, story_without_primary.id]
    expected = {
        story_id: [article.id for article in load_story_members(session, story_id, max_members=2)]
        for story_id in story_ids
    }

    session.expunge_all()
    statements = []
    monkeypatch.setenv("AINEWS_STORY_MATCH_BATCH_READS", mode)

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement.lstrip().upper())

    event.listen(session.bind, "before_cursor_execute", capture)
    try:
        stories, members_by_story = load_story_data(session, story_ids, max_members=2)
    finally:
        event.remove(session.bind, "before_cursor_execute", capture)

    actual = {
        story_id: [article.id for article in members_by_story[story_id]]
        for story_id in story_ids
    }
    assert actual == expected
    assert actual[story_with_primary.id] == [primary.id]
    assert len(actual[story_without_primary.id]) == 2
    assert set(stories) == set(story_ids)
    select_count = sum(statement.startswith("SELECT") for statement in statements)
    if mode == "on":
        assert select_count == 3
    else:
        assert select_count > 3


def test_batched_story_members_empty_input_does_not_query(session):
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(session.bind, "before_cursor_execute", capture)
    try:
        stories, members_by_story = load_story_data(session, [])
    finally:
        event.remove(session.bind, "before_cursor_execute", capture)

    assert stories == {}
    assert members_by_story == {}
    assert statements == []


def test_batched_story_members_reuses_legacy_order_for_score_ties(session, monkeypatch):
    primary = _article(session, title="Primary", suffix="tie-primary")
    tied_first = _article(session, title="First tied member", suffix="tie-first")
    tied_second = _article(session, title="Second tied member", suffix="tie-second")
    story = Story(
        canonical_title="Tied story",
        primary_article_id=primary.id,
        topic_keywords_json="[]",
    )
    session.add(story)
    session.flush()
    session.add_all(
        [
            StoryArticle(story_id=story.id, article_id=primary.id, similarity_score=1.0),
            StoryArticle(story_id=story.id, article_id=tied_first.id, similarity_score=0.8),
            StoryArticle(story_id=story.id, article_id=tied_second.id, similarity_score=0.8),
        ]
    )
    session.commit()
    expected = [row.id for row in load_story_members(session, story.id, max_members=2)]
    session.expunge_all()
    monkeypatch.setenv("AINEWS_STORY_MATCH_BATCH_READS", "on")

    original_batch = story_cluster_story_match._load_story_data_batch_details
    legacy_calls = []

    def reverse_batched_members(*args, **kwargs):
        stories, members, tied_story_ids = original_batch(*args, **kwargs)
        members[story.id] = list(reversed(members[story.id]))
        return stories, members, tied_story_ids

    original_legacy_loader = story_cluster_story_match.load_story_members

    def observe_legacy_order(*args, **kwargs):
        legacy_calls.append(args[1])
        return original_legacy_loader(*args, **kwargs)

    monkeypatch.setattr(
        story_cluster_story_match,
        "_load_story_data_batch_details",
        reverse_batched_members,
    )
    monkeypatch.setattr(
        story_cluster_story_match,
        "load_story_members",
        observe_legacy_order,
    )

    _stories, members_by_story = load_story_data(session, [story.id], max_members=2)

    assert legacy_calls == [story.id]
    assert [row.id for row in members_by_story[story.id]] == expected


def test_story_member_shadow_candidate_failure_returns_legacy(session, monkeypatch):
    from sqlalchemy import text

    from services.ingestion import story_cluster_story_match

    article = _article(session, title="Legacy result", suffix="shadow-candidate-failure")
    story = Story(
        canonical_title="Shadow story",
        primary_article_id=article.id,
        topic_keywords_json="[]",
    )
    session.add(story)
    session.flush()
    session.add(
        StoryArticle(
            story_id=story.id,
            article_id=article.id,
            similarity_score=1.0,
        )
    )
    session.commit()
    monkeypatch.setenv("AINEWS_STORY_MATCH_BATCH_READS", "shadow")

    def fail_inside_candidate(candidate_session, *_args, **_kwargs):
        candidate_session.execute(text("SELECT * FROM missing_shadow_candidate_table"))

    monkeypatch.setattr(story_cluster_story_match, "load_story_data_batch", fail_inside_candidate)

    stories, members = load_story_data(session, [story.id])

    assert set(stories) == {story.id}
    assert [row.id for row in members[story.id]] == [article.id]
    assert session.is_active
    assert session.query(StoryArticle).filter_by(story_id=story.id).count() == 1
