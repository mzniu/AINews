"""Embedding coverage stats for health checks."""
from __future__ import annotations

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from src.db.models.ingestion import ImageRelevanceEvaluation


def image_embedding_stats(session: Session) -> dict[str, int]:
    eligible = (
        session.query(func.count(ImageRelevanceEvaluation.id))
        .filter(ImageRelevanceEvaluation.relevance_grade.in_(("A", "B")))
        .filter(ImageRelevanceEvaluation.local_path.isnot(None))
        .filter(ImageRelevanceEvaluation.local_path != "")
        .scalar()
        or 0
    )
    embedded = (
        session.query(func.count(ImageRelevanceEvaluation.id))
        .filter(ImageRelevanceEvaluation.relevance_grade.in_(("A", "B")))
        .filter(ImageRelevanceEvaluation.embedded_at.isnot(None))
        .scalar()
        or 0
    )
    pending = (
        session.query(func.count(ImageRelevanceEvaluation.id))
        .filter(ImageRelevanceEvaluation.relevance_grade.in_(("A", "B")))
        .filter(ImageRelevanceEvaluation.local_path.isnot(None))
        .filter(ImageRelevanceEvaluation.local_path != "")
        .filter(
            or_(
                ImageRelevanceEvaluation.embedded_at.is_(None),
                ImageRelevanceEvaluation.search_text.is_(None),
            )
        )
        .scalar()
        or 0
    )
    return {
        "eligible": int(eligible),
        "embedded": int(embedded),
        "pending": int(pending),
    }
