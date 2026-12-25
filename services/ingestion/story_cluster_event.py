"""Conservative, explainable event-level evidence for Story clustering.

This module intentionally makes no network calls and never writes Story state.
Its decisions are advisory until the separately configured rollout mode enables
shadow observation or an explicitly validated enforcement path.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import timezone
from difflib import SequenceMatcher
from typing import Any

from src.db.models.ingestion import IngestedArticle

EVENT_MATCH_VERSION = "event-v1"

_ACTIONS: dict[str, tuple[str, ...]] = {
    "release": ("发布", "推出", "上线", "开源", "亮相"),
    "funding": ("融资", "募资", "筹资", "投资", "估值", "ipo", "上市"),
    "people": ("裁员", "招聘", "离职", "任命", "辞职", "团队调整"),
    "financial_result": ("营收", "收入", "利润", "亏损", "市值", "股价", "增长", "下滑"),
    "incident": ("事故", "故障", "中断", "泄露", "攻击", "被罚", "调查"),
    "opinion": ("表示", "认为", "称", "预测", "警告", "观点"),
}
_PRODUCT_VERSION = re.compile(
    r"(?i)(?<![A-Za-z0-9])(gpt|claude|gemini|llama|deepseek|qwen|grok|opus|sonnet|haiku)\s*[- ]?\s*(\d+(?:\.\d+){0,2})(?![A-Za-z0-9.])"
)
_NUMBER_FACT = re.compile(
    r"(?i)(\d+(?:\.\d+)?)\s*(%|％|亿美元|美元|亿元|亿|万元|万|万人|个|款|家|倍)"
)
_LATIN_ENTITY = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Za-z0-9.-]{1,}(?![A-Za-z0-9])")
_CN_ENTITY = re.compile(r"[\u4e00-\u9fff]{2,12}(?:公司|集团|科技|股份|银行|汽车|大学)")
_PUNCTUATION = re.compile(r"[\W_]+", re.UNICODE)
_DENIAL_TERMS = (
    "否认",
    "辟谣",
    "不实",
    "假消息",
    "虚假",
    "并非",
    "不存在",
    "未曾",
    "未发布",
    "未推出",
    "denies",
    "denied",
    "deny",
    "refutes",
    "false claim",
)


@dataclass(frozen=True)
class EventPairDecision:
    label: str
    recommended_action: str
    confidence: float
    reason_codes: tuple[str, ...]
    evidence: dict[str, Any]
    version: str = EVENT_MATCH_VERSION

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["reason_codes"] = list(self.reason_codes)
        return result


def _text(article: IngestedArticle) -> str:
    return "\n".join(
        part.strip()
        for part in (
            article.title or "",
            (article.summary or article.content_text or "")[:2000],
        )
        if part and part.strip()
    )


def _actions(text: str) -> set[str]:
    lowered = text.lower()
    return {name for name, terms in _ACTIONS.items() if any(term in lowered for term in terms)}


def _versions(text: str) -> set[str]:
    return {f"{match.group(1).lower()}{match.group(2)}" for match in _PRODUCT_VERSION.finditer(text)}


def _numbers(text: str) -> set[str]:
    return {
        f"{float(value):g}{unit.lower()}"
        for value, unit in _NUMBER_FACT.findall(text)
    }


def _entities(text: str) -> set[str]:
    latin = {value.lower() for value in _LATIN_ENTITY.findall(text)}
    chinese = {value for value in _CN_ENTITY.findall(text)}
    return latin | chinese


def _event_title(title: str) -> str:
    from services.ingestion.story_cluster import normalize_title

    return _PUNCTUATION.sub("", normalize_title(title or ""))


def _utc_naive(value):
    if value is not None and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def classify_event_pair(
    left: IngestedArticle,
    right: IngestedArticle,
    *,
    config: dict[str, Any] | None = None,
) -> EventPairDecision:
    """Return a deterministic, conservative event relation with evidence."""
    left_text = _text(left)
    right_text = _text(right)
    left_title = _event_title(left.title or "")
    right_title = _event_title(right.title or "")
    title_similarity = (
        SequenceMatcher(None, left_title, right_title).ratio()
        if left_title and right_title
        else 0.0
    )
    left_actions = _actions(left_text)
    right_actions = _actions(right_text)
    left_versions = _versions(left_text)
    right_versions = _versions(right_text)
    left_numbers = _numbers(left_text)
    right_numbers = _numbers(right_text)
    left_entities = _entities(left_text)
    right_entities = _entities(right_text)
    shared_entities = sorted(left_entities & right_entities)
    left_denial = any(term in left_text.lower() for term in _DENIAL_TERMS)
    right_denial = any(term in right_text.lower() for term in _DENIAL_TERMS)
    polarity_conflict = (
        left_denial != right_denial
        and bool(left_actions & right_actions)
    )
    action_conflict = bool(left_actions and right_actions and left_actions.isdisjoint(right_actions))
    version_conflict = bool(left_versions and right_versions and left_versions.isdisjoint(right_versions))
    number_conflict = bool(left_numbers and right_numbers and left_numbers.isdisjoint(right_numbers))
    exact_title = bool(left_title and left_title == right_title)
    left_industry = (left.industry_id or "").strip().lower()
    right_industry = (right.industry_id or "").strip().lower()
    industry_mismatch = bool(left_industry and right_industry and left_industry != right_industry)
    left_published = _utc_naive(left.published_at)
    right_published = _utc_naive(right.published_at)
    publication_gap_hours = (
        round(abs((left_published - right_published).total_seconds()) / 3600, 2)
        if left_published is not None and right_published is not None
        else None
    )
    cfg = config or {}
    event_config = cfg.get("event_match") or {}
    time_window_hours = max(1.0, float(event_config.get("time_window_hours", 96)))

    evidence = {
        "title_similarity": round(title_similarity, 4),
        "exact_normalized_title": exact_title,
        "shared_entities": shared_entities,
        "left_industry": left.industry_id,
        "right_industry": right.industry_id,
        "industry_mismatch": industry_mismatch,
        "publication_gap_hours": publication_gap_hours,
        "time_window_hours": time_window_hours,
        "left_denial": left_denial,
        "right_denial": right_denial,
        "left_actions": sorted(left_actions),
        "right_actions": sorted(right_actions),
        "left_versions": sorted(left_versions),
        "right_versions": sorted(right_versions),
        "left_key_numbers": sorted(left_numbers),
        "right_key_numbers": sorted(right_numbers),
        "hard_conflicts": {
            "polarity": polarity_conflict,
            "event_action": action_conflict,
            "product_version": version_conflict,
            "key_number": number_conflict,
        },
    }

    reasons: list[str] = []
    if polarity_conflict:
        reasons.append("polarity_conflict")
    if action_conflict:
        reasons.append("event_action_conflict")
    if version_conflict:
        reasons.append("product_version_conflict")
    if number_conflict:
        reasons.append("key_number_conflict")

    # Contradictory facts always override title similarity.
    if polarity_conflict:
        label, action, confidence = "different_event", "no_match", 0.98
    elif action_conflict:
        label, action, confidence = "different_event", "no_match", 0.97
    elif version_conflict:
        label, action, confidence = "related_event", "needs_review", 0.96
    elif number_conflict:
        label, action, confidence = "uncertain", "needs_review", 0.82
    elif exact_title or title_similarity >= 0.94:
        label, action, confidence = "same_event", "auto_match", 0.99
        reasons.append("near_duplicate")
    else:
        label, action, confidence = "uncertain", "needs_review", 0.4
        reasons.append("insufficient_event_evidence")

    if not shared_entities and action == "auto_match":
        # Identical generic wording without a shared identified subject is not
        # sufficient evidence for automatic event grouping.
        label, action, confidence = "uncertain", "needs_review", 0.7
        reasons.append("subject_not_confirmed")

    if industry_mismatch and action == "auto_match":
        label, action, confidence = "uncertain", "needs_review", 0.74
        reasons.append("industry_mismatch")

    if (
        publication_gap_hours is not None
        and publication_gap_hours > time_window_hours
        and action == "auto_match"
    ):
        label, action, confidence = "uncertain", "needs_review", 0.72
        reasons.append("publication_gap_large")

    configured_version = ((cfg.get("event_match") or {}).get("version") or EVENT_MATCH_VERSION)
    return EventPairDecision(
        label=label,
        recommended_action=action,
        confidence=confidence,
        reason_codes=tuple(dict.fromkeys(reasons)),
        evidence=evidence,
        version=str(configured_version),
    )
