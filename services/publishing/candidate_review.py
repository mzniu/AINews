"""Read-only review scores for the candidate pool."""
from __future__ import annotations

import json
import math
from typing import Any

from services.ingestion.editorial_scorer import resolve_editorial_fit


def _score(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    return score if math.isfinite(score) and 0 <= score <= 100 else None


def _section(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def candidate_article_review(
    *,
    title: str,
    summary: str | None,
    content_text: str | None,
    score_total: float | None,
    score_breakdown_json: str | None,
) -> dict:
    try:
        breakdown = json.loads(score_breakdown_json or "{}")
    except (TypeError, json.JSONDecodeError):
        breakdown = {}
    if not isinstance(breakdown, dict):
        breakdown = {}

    final = _section(breakdown, "final")
    industry = _score(score_total)
    if industry is None:
        industry = _score(final.get("industry_total"))
    if industry is None:
        industry = _score(_section(breakdown, "industry").get("total"))
    viral = _score(final.get("viral_total"))
    if viral is None:
        viral = _score(_section(breakdown, "viral").get("total"))

    editorial = resolve_editorial_fit(
        stored=_section(breakdown, "editorial_fit"),
        title=title,
        summary=summary,
        content_text=content_text,
    )
    editorial_total = editorial["score"]
    available = [
        (weight, score)
        for weight, score in ((35, industry), (35, viral), (30, editorial_total))
        if score is not None
    ]
    return {
        "industry_total": industry,
        "viral_total": viral,
        "editorial_total": editorial_total,
        "editorial_priority": round(
            sum(weight * score for weight, score in available) / sum(weight for weight, _ in available),
            2,
        ),
        "editorial_fit": editorial,
    }
