"""Pick the best-scored image for video cover."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation, StoryAsset


def _verdict_rank(breakdown: dict[str, Any]) -> int:
    return {"readable": 3, "fixable": 2, "weak_for_spread": 1}.get(
        str(breakdown.get("frame_verdict") or ""), 0
    )


def _cover_fit_score(evaluation: ImageRelevanceEvaluation) -> float:
    if not evaluation.breakdown_json:
        return float(evaluation.relevance_score or 0)
    try:
        breakdown = json.loads(evaluation.breakdown_json)
    except json.JSONDecodeError:
        return float(evaluation.relevance_score or 0)
    if breakdown.get("spread_score") is not None:
        return float(breakdown["spread_score"])
    chronicle = ((breakdown.get("frames") or {}).get("9:16") or {}).get("chronicle") or {}
    if chronicle.get("spread_score") is not None:
        return float(chronicle["spread_score"])
    dims = breakdown.get("dimensions") or {}
    cover = dims.get("cover_fit") or {}
    try:
        return float(cover.get("score") or evaluation.relevance_score or 0)
    except (TypeError, ValueError):
        return float(evaluation.relevance_score or 0)


def _resolve_local_path(
    session: Session,
    evaluation: ImageRelevanceEvaluation,
    article_images: dict[str, ArticleImage],
) -> str | None:
    if evaluation.local_path:
        return evaluation.local_path
    if evaluation.source_type == "article_image":
        row = article_images.get(evaluation.source_id)
        if row and row.download_status == "ok" and row.local_path:
            return row.local_path
        return None
    if evaluation.source_type == "story_asset":
        asset = session.get(StoryAsset, evaluation.source_id)
        if not asset:
            return None
        try:
            payload = json.loads(asset.payload_json or "{}")
        except json.JSONDecodeError:
            return None
        local_path = payload.get("local_path")
        return str(local_path).strip() if local_path else None
    return None


def pick_best_cover_image(session: Session, article_id: str) -> dict[str, Any] | None:
    evaluations = (
        session.query(ImageRelevanceEvaluation)
        .filter_by(article_id=article_id)
        .order_by(ImageRelevanceEvaluation.relevance_rank.asc())
        .all()
    )
    if not evaluations:
        return None

    article_images = {
        row.id: row
        for row in session.query(ArticleImage).filter_by(article_id=article_id).all()
    }
    candidates: list[dict[str, Any]] = []
    for evaluation in evaluations:
        local_path = _resolve_local_path(session, evaluation, article_images)
        if not local_path:
            continue
        try:
            breakdown = json.loads(evaluation.breakdown_json or "{}")
        except json.JSONDecodeError:
            breakdown = {}
        candidates.append(
            {
                "local_path": local_path,
                "cover_fit_score": _cover_fit_score(evaluation),
                "relevance_score": float(evaluation.relevance_score or 0),
                "relevance_grade": evaluation.relevance_grade,
                "frame_verdict": breakdown.get("frame_verdict"),
                "source_type": evaluation.source_type,
                "source_id": evaluation.source_id,
            }
        )

    if not candidates:
        return None

    candidates.sort(
        key=lambda item: (
            _verdict_rank({"frame_verdict": item.get("frame_verdict")}),
            item["cover_fit_score"],
            item["relevance_score"],
        ),
        reverse=True,
    )
    return candidates[0]
