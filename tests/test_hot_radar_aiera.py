"""Aiera ASI 爆点 board: parse, refresh, match, snapshot view."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from services.ingestion.aiera_baodian import parse_aiera_board_html
from services.ingestion.hot_radar_batch import batch_match_hot_radar, match_candidate_to_hot_radar_match
from services.ingestion.hot_radar_discovery import is_url_blocked
from services.ingestion.hot_radar_service import (
    get_hot_radar_snapshot_view,
    refresh_hot_radar,
    seed_hot_radar_snapshot,
)
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import HotRadarArticleMatch, HotRadarSnapshot, IngestedArticle, IngestionSource

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "aiera" / "home_board.html"


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="aiera_asi",
            slug="aiera_asi",
            display_name="新智元·秒追",
            adapter_class="aiera_asi",
            enabled=True,
        )
    )
    session.commit()
    yield session
    session.close()


@pytest.fixture()
def aiera_cfg(tmp_path, monkeypatch):
    cfg_path = tmp_path / "hot_radar.yaml"
    cfg_path.write_text(
        """
enabled: true
provider: tophub
max_age_minutes: 1440
title_match_threshold: 0.72
boards:
  - id: aiera_baodian
    provider: aiera
    name: 新智元
    display: ASI爆点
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
  enabled: true
  blocked_domains:
    - x.com
    - twitter.com
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.hot_radar_settings.HOT_RADAR_BASE_PATH", cfg_path)
    monkeypatch.setattr("services.ingestion.hot_radar_settings.HOT_RADAR_LOCAL_PATH", tmp_path / "hot_radar.local.yaml")
    monkeypatch.setenv("AINEWS_DISABLE_EFFECTIVE_CONFIG", "1")
    return cfg_path


def test_parse_board_handles_bracket_in_title():
    html = FIXTURE.read_text(encoding="utf-8")
    items = parse_aiera_board_html(html)
    assert len(items) == 2
    first = items[0]
    assert first["rank"] == 1
    assert "GPT-6] leaked" in first["title"]
    assert first["heat_label"] == "1088万"
    assert first["heat_value"] == 10_880_000
    assert first["url"] == "https://x.com/elonmusk/status/2109269410879819885"
    assert first["external_id"] == "2109269410879819885"


def test_parse_board_missing_raises():
    with pytest.raises(ValueError, match="BOARD"):
        parse_aiera_board_html("<html><body>no board</body></html>")


def test_x_com_is_blocked(aiera_cfg):
    assert is_url_blocked("https://x.com/elonmusk/status/1") is True
    assert is_url_blocked("https://twitter.com/foo/status/2") is True


def test_refresh_writes_aiera_snapshot(db_session, aiera_cfg, monkeypatch):
    html = FIXTURE.read_text(encoding="utf-8")
    monkeypatch.setattr(
        "services.ingestion.aiera_baodian.get_text",
        lambda url, **_: html,
    )
    result = refresh_hot_radar(db_session, force=True)
    assert result["status"] == "refreshed"
    assert result["source"] == "tophub"
    snap = (
        db_session.query(HotRadarSnapshot)
        .filter_by(source="aiera", board="aiera_baodian")
        .one()
    )
    assert snap.item_count == 2
    assert snap.error_message is None


def test_snapshot_view_reads_aiera(db_session, aiera_cfg):
    seed_hot_radar_snapshot(
        db_session,
        source="aiera",
        board="aiera_baodian",
        items=[
            {
                "rank": 1,
                "title": "马斯克晒Grok全自动买乐高",
                "url": "https://x.com/elonmusk/status/1",
                "heat_label": "1088万",
                "heat_value": 10_880_000,
            }
        ],
    )
    view = get_hot_radar_snapshot_view(db_session)
    assert view["source"] == "tophub"
    board = next(b for b in view["boards"] if b["board_id"] == "aiera_baodian")
    assert board["status"] == "ready"
    assert board["item_count"] == 1
    assert board["items"][0]["title"].startswith("马斯克")


def test_match_reads_aiera_snapshot(db_session, aiera_cfg):
    title = "马斯克晒Grok全自动买乐高，惨遭全网开盒"
    seed_hot_radar_snapshot(
        db_session,
        source="aiera",
        board="aiera_baodian",
        items=[
            {
                "rank": 1,
                "title": title,
                "url": "https://x.com/elonmusk/status/1",
                "heat_label": "1088万",
                "heat_value": 10_880_000,
            }
        ],
    )
    db_session.add(
        IngestedArticle(
            id="art1",
            source_id="aiera_asi",
            canonical_url="https://aiera.com.cn/asi-item.html?id=abc",
            title=title,
            published_at=datetime.utcnow(),
            status="fetched",
        )
    )
    db_session.commit()
    stats = batch_match_hot_radar(db_session)
    assert stats["matched_articles"] >= 1
    row = db_session.query(HotRadarArticleMatch).filter_by(article_id="art1").one()
    assert row.board_hashid == "aiera_baodian"
    from services.ingestion.hot_radar_batch import get_persisted_match

    mapped = match_candidate_to_hot_radar_match(get_persisted_match(db_session, "art1"))
    assert mapped.source == "aiera"
    assert mapped.board == "aiera_baodian"
