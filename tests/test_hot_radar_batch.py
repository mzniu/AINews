"""Tests for hot radar batch matching, scoring factors, inheritance, discovery."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from services.ingestion.hot_radar_batch import (
    apply_story_inheritance,
    batch_match_hot_radar,
    get_persisted_match,
    match_candidate_to_hot_radar_match,
)
from services.ingestion.hot_radar_matching import compute_final_confidence, compute_time_factor
from services.ingestion.hot_radar_service import seed_hot_radar_snapshot
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import HotRadarArticleMatch, IngestedArticle, IngestionSource, Story, StoryArticle


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="ithome_it",
            slug="ithome_it",
            display_name="IT之家",
            adapter_class="ithome_news",
            enabled=True,
        )
    )
    session.commit()
    yield session
    session.close()


@pytest.fixture()
def hot_radar_cfg(tmp_path, monkeypatch):
    cfg_path = tmp_path / "hot_radar.yaml"
    cfg_path.write_text(
        """
enabled: true
provider: tophub
access_key: test-key
boards:
  - id: test_board
    hashid: testhashid01
    name: 测试平台
    display: AI榜
    enabled: true
    weight: 1.0
matching:
  min_confidence: 0.6
  title_similarity_threshold: 0.72
  time_window_hours: 48
  use_embedding_in_gray: false
batch:
  rescore_days: 30
  rescore_on_refresh: false
discovery:
  enabled: false
inheritance:
  enabled: true
  confidence_factor: 0.85
  rank_penalty: 3
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.hot_radar_settings.HOT_RADAR_BASE_PATH", cfg_path)
    monkeypatch.setattr("services.ingestion.hot_radar_settings.HOT_RADAR_LOCAL_PATH", tmp_path / "hot_radar.local.yaml")
    monkeypatch.setenv("AINEWS_DISABLE_EFFECTIVE_CONFIG", "1")
    return cfg_path


def test_batch_match_persists_url_match(db_session, hot_radar_cfg):
    snapshot = seed_hot_radar_snapshot(
        db_session,
        board="testhashid01",
        items=[
            {
                "rank": 2,
                "title": "OpenAI 发布新模型",
                "url": "https://m.ithome.com/html/992565.htm",
                "heat_label": "79万",
            }
        ],
    )
    article = IngestedArticle(
        source_id="ithome_it",
        canonical_url="https://www.ithome.com/0/992/565.htm",
        title="OpenAI 发布新模型，性能大幅提升",
        published_at=datetime.utcnow() - timedelta(hours=6),
    )
    db_session.add(article)
    db_session.commit()

    result = batch_match_hot_radar(db_session)
    assert result["matched_articles"] >= 1

    match = get_persisted_match(db_session, article.id)
    assert match is not None
    assert match.rank == 2
    assert match.match_method.startswith("url")
    assert match.confidence >= 0.6

    row = db_session.query(HotRadarArticleMatch).filter_by(article_id=article.id).one()
    assert row.snapshot_id == snapshot.id


def test_batch_match_reuses_items_per_snapshot_without_changing_matches(
    db_session, hot_radar_cfg, monkeypatch
):
    from sqlalchemy import event

    from services.ingestion import hot_radar_batch
    from services.ingestion.hot_radar_settings import load_hot_radar_config

    first_snapshot = seed_hot_radar_snapshot(
        db_session,
        board="testhashid01",
        items=[
            {
                "rank": index,
                "title": f"OpenAI 发布新模型 {index}",
                "url": f"https://example.test/hot/{index}",
            }
            for index in range(1, 4)
        ],
    )
    second_snapshot = seed_hot_radar_snapshot(
        db_session,
        board="testhashid01",
        items=[
            {
                "rank": index,
                "title": f"OpenAI 发布新模型 {index}",
                "url": f"https://example.test/updated/{index}",
            }
            for index in range(1, 4)
        ],
    )
    created_at = datetime.utcnow()
    articles = [
        IngestedArticle(
            source_id="ithome_it",
            canonical_url=f"https://example.test/article/{index}",
            title=f"OpenAI 发布新模型 {(index % 3) + 1}",
            published_at=created_at - timedelta(minutes=10),
            created_at=created_at - timedelta(minutes=index),
        )
        for index in range(6)
    ]
    db_session.add_all(articles)
    db_session.commit()
    config = load_hot_radar_config()

    outcomes = {}
    query_counts = {}
    statements = []
    latest_call = {"count": 0}

    def switch_snapshot(_db, *, source, board):
        latest_call["count"] += 1
        return first_snapshot if latest_call["count"] <= len(articles) // 2 else second_snapshot

    monkeypatch.setattr(hot_radar_batch, "get_latest_snapshot", switch_snapshot)

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.lstrip().upper().startswith("SELECT") and "hot_radar_items" in statement.lower():
            statements.append(statement)

    event.listen(db_session.bind, "before_cursor_execute", capture)
    try:
        for mode in ("off", "on"):
            monkeypatch.setenv("AINEWS_HOT_RADAR_ITEM_CACHE", mode)
            latest_call["count"] = 0
            db_session.query(HotRadarArticleMatch).delete(synchronize_session=False)
            db_session.commit()
            statements.clear()
            result = batch_match_hot_radar(db_session, config=config)
            query_counts[mode] = len(statements)
            rows = (
                db_session.query(HotRadarArticleMatch)
                .filter(HotRadarArticleMatch.article_id.in_([article.id for article in articles]))
                .all()
            )
            outcomes[mode] = sorted(
                (
                    row.article_id,
                    row.snapshot_id,
                    row.hot_item_id,
                    row.board_hashid,
                    row.rank,
                    row.effective_rank,
                    row.confidence,
                    row.match_method,
                )
                for row in rows
            )
            assert result["matched_articles"] == len(articles)
            assert set(result["article_ids"]) == {article.id for article in articles}
    finally:
        event.remove(db_session.bind, "before_cursor_execute", capture)

    assert outcomes["on"] == outcomes["off"]
    assert query_counts == {"off": len(articles), "on": 2}
    outcomes_by_article = {row[0]: row for row in outcomes["on"]}
    assert all(
        outcomes_by_article[article.id][1] == first_snapshot.id
        for article in articles[: len(articles) // 2]
    )
    assert all(
        outcomes_by_article[article.id][1] == second_snapshot.id
        for article in articles[len(articles) // 2 :]
    )


def test_compute_time_factor_decays_outside_window():
    cfg = {"time_window_hours": 24, "time_decay_per_day": 0.2, "time_factor_floor": 0.6}
    now = datetime.utcnow()
    factor = compute_time_factor(
        article_published_at=now - timedelta(hours=72),
        snapshot_fetched_at=now,
        config=cfg,
    )
    assert factor < 1.0
    assert factor >= 0.6


def test_board_weight_reduces_confidence(hot_radar_cfg):
    cfg = {"matching": {"min_confidence": 0.6}}
    low = compute_final_confidence(0.9, board_weight=0.5, time_factor=1.0)
    high = compute_final_confidence(0.9, board_weight=1.0, time_factor=1.0)
    assert low < high


def test_story_inheritance_grants_match_to_cluster_peer(db_session, hot_radar_cfg):
    snapshot = seed_hot_radar_snapshot(
        db_session,
        board="testhashid01",
        items=[
            {
                "rank": 1,
                "title": "OpenAI 发布新模型",
                "url": "https://example.com/a",
                "heat_label": "10万",
            }
        ],
    )
    story = Story(canonical_title="OpenAI 发布新模型")
    db_session.add(story)
    db_session.flush()

    matched_article = IngestedArticle(
        source_id="ithome_it",
        canonical_url="https://example.com/a",
        title="OpenAI 发布新模型",
        story_id=story.id,
    )
    peer_article = IngestedArticle(
        source_id="ithome_it",
        canonical_url="https://example.com/b",
        title="行业评述：大模型竞争进入新阶段",
        story_id=story.id,
    )
    db_session.add_all([matched_article, peer_article])
    db_session.commit()

    batch_match_hot_radar(db_session)
    inherited = apply_story_inheritance(db_session)
    assert inherited >= 1

    peer_match = get_persisted_match(db_session, peer_article.id)
    assert peer_match is not None
    assert peer_match.match_method == "story_inherit"
    assert peer_match.inherited_from_article_id == matched_article.id


def test_match_candidate_to_hot_radar_match_exposes_effective_rank():
    from services.ingestion.hot_radar_batch import MatchCandidate

    candidate = MatchCandidate(
        rank=2,
        effective_rank=7,
        confidence=0.75,
        heat_label="79万",
        heat_value=790000,
        hot_title="title",
        hot_url="https://example.com",
        match_method="title_similarity",
        board="hash",
        board_id="bid",
        board_name="平台",
        board_display="AI",
        snapshot_id="snap-test",
    )
    match = match_candidate_to_hot_radar_match(candidate)
    assert match.rank == 7
    assert match.confidence == 0.75
