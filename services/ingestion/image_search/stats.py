"""Embedding coverage stats for health checks."""
from __future__ import annotations

from sqlalchemy import case, func, or_
from sqlalchemy.orm import Session

from src.db.models.ingestion import ImageRelevanceEvaluation


def image_embedding_stats(session: Session) -> dict[str, int]:
    eligible_path = (
        ImageRelevanceEvaluation.local_path.isnot(None)
        & (ImageRelevanceEvaluation.local_path != "")
    )
    eligible = ImageRelevanceEvaluation.relevance_grade.in_(("A", "B"))
    row = session.query(
        func.sum(case((eligible & eligible_path, 1), else_=0)),
        func.sum(case((eligible & ImageRelevanceEvaluation.embedded_at.isnot(None), 1), else_=0)),
        func.sum(
            case(
                (
                    eligible
                    & eligible_path
                    & or_(
                        ImageRelevanceEvaluation.embedded_at.is_(None),
                        ImageRelevanceEvaluation.search_text.is_(None),
                    ),
                    1,
                ),
                else_=0,
            )
        ),
    ).one()
    return {
        "eligible": int(row[0] or 0),
        "embedded": int(row[1] or 0),
        "pending": int(row[2] or 0),
    }
