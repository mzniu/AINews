"""Event-level story clustering decisions must be conservative and explainable."""
from __future__ import annotations

from datetime import datetime

from services.ingestion.story_cluster_event import classify_event_pair
from src.db.models.ingestion import IngestedArticle


def _article(
    title: str,
    *,
    content: str = "",
    published_at=None,
    suffix: str = "1",
    industry_id: str | None = None,
):
    return IngestedArticle(
        id=suffix,
        title=title,
        summary=content,
        content_text=content,
        published_at=published_at or datetime(2026, 12, 19, 8),
        industry_id=industry_id,
        keywords_json="[]",
    )


def test_near_duplicate_coverage_is_classified_as_same_event():
    left = _article(
        "OpenAI 发布 GPT-5.2，新增多模态能力",
        content="OpenAI 今天发布 GPT-5.2，新增多模态能力。",
        suffix="left",
    )
    right = _article(
        "刚刚！OpenAI发布GPT-5.2新增多模态能力",
        content="OpenAI 今天发布 GPT-5.2，新增多模态能力。",
        suffix="right",
    )

    result = classify_event_pair(left, right)

    assert result.label == "same_event"
    assert result.recommended_action == "auto_match"
    assert "near_duplicate" in result.reason_codes


def test_same_company_different_event_is_a_hard_negative():
    left = _article("OpenAI发布GPT-5模型", suffix="left")
    right = _article("OpenAI宣布裁员，调整产品团队", suffix="right")

    result = classify_event_pair(left, right)

    assert result.label == "different_event"
    assert result.recommended_action == "no_match"
    assert "event_action_conflict" in result.reason_codes


def test_same_product_with_different_versions_needs_review():
    left = _article("OpenAI发布GPT-5模型", suffix="left")
    right = _article("OpenAI发布GPT-5.2模型", suffix="right")

    result = classify_event_pair(left, right)

    assert result.label in {"related_event", "different_event"}
    assert result.recommended_action != "auto_match"
    assert "product_version_conflict" in result.reason_codes


def test_conflicting_key_numbers_never_auto_merge():
    left = _article("OpenAI称营收增长20%", suffix="left")
    right = _article("OpenAI称营收增长35%", suffix="right")

    result = classify_event_pair(left, right)

    assert result.recommended_action != "auto_match"
    assert "key_number_conflict" in result.reason_codes


def test_shared_company_and_topic_without_event_evidence_is_uncertain():
    left = _article("Anthropic AI 行业动态", suffix="left")
    right = _article("Anthropic AI 最新进展", suffix="right")

    result = classify_event_pair(left, right)

    assert result.label == "uncertain"
    assert result.recommended_action == "needs_review"


def test_event_pair_evidence_is_json_serializable_and_versioned():
    result = classify_event_pair(
        _article("OpenAI发布GPT-5模型", suffix="left"),
        _article("OpenAI发布GPT-5模型", suffix="right"),
    )

    assert result.version
    assert 0 <= result.confidence <= 1
    assert isinstance(result.evidence, dict)
    assert result.to_dict()["label"] == result.label


def test_punctuation_only_title_difference_is_normalized_as_exact():
    result = classify_event_pair(
        _article("OpenAI发布GPT-5模型。", suffix="left"),
        _article("OpenAI发布GPT-5模型！", suffix="right"),
    )

    assert result.evidence["exact_normalized_title"] is True
    assert result.label == "same_event"


def test_denial_and_assertion_are_a_hard_conflict():
    result = classify_event_pair(
        _article("OpenAI否认裁员传闻", suffix="denial"),
        _article("OpenAI裁员调整产品团队", suffix="assertion"),
    )

    assert result.label == "different_event"
    assert result.recommended_action == "no_match"
    assert "polarity_conflict" in result.reason_codes


def test_different_industry_is_review_evidence_for_an_exact_title():
    result = classify_event_pair(
        _article("OpenAI发布GPT-5模型", suffix="left", industry_id="tech/ai"),
        _article("OpenAI发布GPT-5模型", suffix="right", industry_id="finance"),
    )

    assert result.recommended_action == "needs_review"
    assert "industry_mismatch" in result.reason_codes


def test_large_publication_gap_is_review_evidence():
    result = classify_event_pair(
        _article("OpenAI发布GPT-5模型", suffix="left", published_at=datetime(2026, 12, 1)),
        _article("OpenAI发布GPT-5模型", suffix="right", published_at=datetime(2026, 12, 19)),
    )

    assert result.recommended_action == "needs_review"
    assert result.evidence["publication_gap_hours"] == 432
    assert "publication_gap_large" in result.reason_codes


def test_missing_publication_date_does_not_supply_time_evidence():
    left = _article("OpenAI发布GPT-5模型", suffix="left")
    right = _article("OpenAI发布GPT-5模型", suffix="right")
    left.published_at = None
    right.published_at = None

    result = classify_event_pair(left, right)

    assert result.evidence["publication_gap_hours"] is None
    assert result.label == "same_event"
