"""Vector-backed image asset list (for /image-assets)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from services.ingestion.embedding_service import embed_query
from services.ingestion.image_search.capability import get_image_search_capability
from services.ingestion.image_search.config import load_image_search_config
from services.ingestion.image_search.index import knn_image_evaluations
from src.db.models.ingestion import ImageRelevanceEvaluation


def list_assets_by_vector(
    session: Session,
    query_text: str,
    *,
    industry_id: str | None,
    grade: str | None,
    article_id: str | None,
    min_score: float | None,
    limit: int,
) -> tuple[list[tuple[ImageRelevanceEvaluation, str, float | None]], dict[str, Any]]:
    """
    Returns (rows as (eval, article_title), meta).
    meta: search_mode, total_is_approximate, total
    """
    meta: dict[str, Any] = {
        "search_mode": "keyword",
        "total_is_approximate": False,
    }
    if get_image_search_capability() != "pgvector":
        return [], meta

    vec = embed_query(query_text.strip())
    if not vec:
        return [], meta

    search_cfg = load_image_search_config().get("search") or {}
    knn_limit = max(int(limit), int(search_cfg.get("knn_limit", 80)))

    if grade:
        grades = [grade.upper()]
    else:
        grades = ["A", "B", "C", "D"]

    hits: list[tuple[ImageRelevanceEvaluation, str, float]] = []
    seen: set[str] = set()
    for g in grades:
        for hit in knn_image_evaluations(
            session,
            vec,
            industry_id=industry_id,
            grade=g,
            exclude_article_id=None,
            limit=knn_limit,
            min_relevance_score=min_score,
        ):
            if hit.eval_id in seen:
                continue
            seen.add(hit.eval_id)
            ev = session.get(ImageRelevanceEvaluation, hit.eval_id)
            if ev is None:
                continue
            if article_id and ev.article_id != article_id:
                continue
            hits.append((ev, hit.source_article_title or "", hit.cosine_distance))

    hits.sort(key=lambda row: row[2])
    trimmed = hits[:limit]
    rows = [(ev, title, dist) for ev, title, dist in trimmed]
    meta["search_mode"] = "vector"
    meta["total_is_approximate"] = True
    meta["total"] = len(hits)
    return rows, meta
