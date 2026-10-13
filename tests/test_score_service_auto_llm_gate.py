"""LLM gate before post-score media pipeline."""
from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest

from services.ingestion.score_service import (
    apply_score_to_article,
    resolve_post_score_automation_eligible,
    resolve_should_run_llm_review,
)
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import IngestedArticle, IngestionSource


@pytest.fixture
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "auto_llm_gate.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    factory = get_session_factory()
    session = factory()
    session.add(
        IngestionSource(
            id="src1",
            slug="src1",
            display_name="Test",
            adapter_class="aitnt_news",
            enabled=True,
            schedule_cron="0 * * * *",
        )
    )
    session.commit()
    yield session
    session.close()


def _scoring_cfg(*, auto_llm_enabled: bool = True) -> dict:
    return {
        "grades": {"S": 85, "A": 70, "B": 55, "C": 40},
        "post_score_automation": {
            "enabled": True,
            "auto_llm": {"enabled": auto_llm_enabled, "min_grade": "A"},
            "media_pipeline": {
                "trigger": {"min_grade": "S", "min_score": 80, "logic": "or"},
            },
        },
    }


def test_resolve_should_run_llm_when_rule_hits_pipeline_trigger():
    cfg = _scoring_cfg()
    assert resolve_should_run_llm_review(
        cfg=cfg,
        rule_grade="S",
        rule_total=88.0,
        use_llm=False,
        auto_llm_for_sa=False,
    )


def test_resolve_should_not_run_llm_when_rule_below_trigger():
    cfg = _scoring_cfg()
    assert not resolve_should_run_llm_review(
        cfg=cfg,
        rule_grade="B",
        rule_total=60.0,
        use_llm=False,
        auto_llm_for_sa=False,
    )


def test_resolve_should_run_llm_when_viral_s_even_if_industry_below():
    cfg = _scoring_cfg()
    assert resolve_should_run_llm_review(
        cfg=cfg,
        rule_grade="B",
        rule_total=60.0,
        use_llm=False,
        auto_llm_for_sa=False,
        viral_grade="S",
    )


def test_resolve_post_score_eligible_when_viral_s_with_llm():
    cfg = _scoring_cfg()
    ok, reason = resolve_post_score_automation_eligible(
        cfg=cfg,
        rule_grade="A",
        rule_total=75.0,
        final_grade="A",
        final_total=75.0,
        llm_payload={"comment": "ok"},
        viral_grade="S",
    )
    assert ok is True
    assert reason is None


def test_resolve_post_score_requires_llm_payload_when_rule_eligible():
    cfg = _scoring_cfg()
    ok, reason = resolve_post_score_automation_eligible(
        cfg=cfg,
        rule_grade="S",
        rule_total=88.0,
        final_grade="S",
        final_total=88.0,
        llm_payload=None,
    )
    assert not ok
    assert reason == "auto_llm_required_but_missing"


@patch("services.ingestion.score_service.maybe_run_post_score_automation")
@patch("services.ingestion.score_service.generate_score_review")
@patch("services.ingestion.score_service.match_article_hot_radar", return_value=None)
@patch("services.ingestion.score_service.ensure_fresh_hot_radar")
@patch("services.ingestion.score_service._merge_scoring_config")
def test_llm_downgrade_skips_media_enqueue(
    mock_cfg,
    mock_ensure,
    mock_match,
    mock_llm,
    mock_auto,
    db_session,
):
    mock_cfg.return_value = _scoring_cfg()
    mock_llm.return_value = {
        "comment": "弱选题",
        "adjusted_grade": "B",
        "adjusted_score": 58.0,
    }
    article = IngestedArticle(
        id="art_downgrade",
        source_id="src1",
        canonical_url="https://example.com/d",
        title="t",
        content_text="c",
        published_at=datetime.utcnow(),
    )
    db_session.add(article)
    db_session.flush()

    with patch("services.ingestion.score_service.score_article") as mock_score:
        from services.ingestion.article_scorer import ArticleScoreResult

        mock_score.return_value = ArticleScoreResult(
            profile="flash_news",
            total=88.0,
            grade="S",
            dimensions=[],
            bonuses=[],
            penalties=[],
            recommendation="",
        )
        result = apply_score_to_article(db_session, article, use_llm=False)

    mock_llm.assert_called_once()
    mock_auto.assert_not_called()
    assert result["post_score_automation"]["skipped"] is True
    assert result["post_score_automation_skip_reason"] == "below_media_pipeline_threshold_after_llm"
    assert article.score_grade == "B"


@patch("services.ingestion.score_service.maybe_run_post_score_automation")
@patch("services.ingestion.score_service.generate_score_review")
@patch("services.ingestion.score_service.match_article_hot_radar", return_value=None)
@patch("services.ingestion.score_service.ensure_fresh_hot_radar")
@patch("services.ingestion.score_service._merge_scoring_config")
def test_rule_eligible_llm_confirms_enqueues(
    mock_cfg,
    mock_ensure,
    mock_match,
    mock_llm,
    mock_auto,
    db_session,
):
    mock_cfg.return_value = _scoring_cfg()
    mock_llm.return_value = {"comment": "强", "adjusted_grade": "S", "adjusted_score": 90.0}
    mock_auto.return_value = {"enqueued": True, "job_id": "j1"}
    article = IngestedArticle(
        id="art_ok",
        source_id="src1",
        canonical_url="https://example.com/ok",
        title="t",
        content_text="c",
        published_at=datetime.utcnow(),
    )
    db_session.add(article)
    db_session.flush()

    with patch("services.ingestion.score_service.score_article") as mock_score:
        from services.ingestion.article_scorer import ArticleScoreResult

        mock_score.return_value = ArticleScoreResult(
            profile="flash_news",
            total=85.0,
            grade="S",
            dimensions=[],
            bonuses=[],
            penalties=[],
            recommendation="",
        )
        result = apply_score_to_article(db_session, article, use_llm=False)

    mock_auto.assert_called_once()
    assert result["post_score_automation"]["enqueued"] is True
    assert result["llm_used"] is True
