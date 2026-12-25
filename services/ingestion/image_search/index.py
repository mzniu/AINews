"""pgvector KNN for image relevance evaluations."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from services.industry.query_filter import resolve_list_industry_id
from services.ingestion.image_search.capability import get_image_search_capability


@dataclass(frozen=True)
class ImageSearchHit:
    eval_id: str
    cosine_distance: float
    relevance_score: float | None
    source_article_title: str | None


def knn_image_evaluations(
    session: Session,
    query_vector: list[float],
    *,
    industry_id: str | None,
    grade: str,
    exclude_article_id: str | None,
    limit: int = 80,
    min_relevance_score: float | None = None,
    admit_by_verdict: bool = False,
    any_industry: bool = False,
) -> list[ImageSearchHit]:
    if get_image_search_capability() != "pgvector":
        return []
    if not query_vector:
        return []
    if admit_by_verdict and min_relevance_score is None:
        raise ValueError("admit_by_verdict requires min_score")

    vec_literal = "[" + ",".join(f"{v:.8f}" for v in query_vector) + "]"

    # Avoid ``(:param IS NULL OR col != :param)`` — psycopg cannot infer param types.
    optional_filters = ""
    params: dict[str, Any] = {
        "qvec": vec_literal,
        "grade": grade.upper(),
        "lim": int(limit),
    }
    if not any_industry:
        optional_filters += "          AND a.industry_id = :industry_id\n"
        params["industry_id"] = resolve_list_industry_id(industry_id)
    if exclude_article_id:
        optional_filters += "          AND e.article_id != :exclude_id\n"
        params["exclude_id"] = exclude_article_id
    if admit_by_verdict:
        optional_filters += (
            "          AND (e.breakdown_json::jsonb->>'frame_verdict') IS DISTINCT FROM 'weak_for_spread'\n"
            "          AND (\n"
            "            (e.breakdown_json::jsonb->>'frame_verdict') IN ('readable', 'fixable')\n"
            "            OR e.relevance_score >= :min_score\n"
            "          )\n"
        )
        params["min_score"] = min_relevance_score
    elif min_relevance_score is not None:
        optional_filters += "          AND e.relevance_score >= :min_score\n"
        params["min_score"] = min_relevance_score

    sql = text(
        f"""
        SELECT
            e.id AS eval_id,
            (e.search_embedding <=> CAST(:qvec AS vector)) AS distance,
            e.relevance_score AS relevance_score,
            a.title AS source_article_title
        FROM image_relevance_evaluations e
        INNER JOIN ingested_articles a ON a.id = e.article_id
        WHERE e.relevance_grade = :grade
          AND e.search_embedding IS NOT NULL
{optional_filters}        ORDER BY e.search_embedding <=> CAST(:qvec AS vector)
        LIMIT :lim
        """
    )
    rows = session.execute(sql, params).mappings().all()

    return [
        ImageSearchHit(
            eval_id=row["eval_id"],
            cosine_distance=float(row["distance"]),
            relevance_score=float(row["relevance_score"])
            if row["relevance_score"] is not None
            else None,
            source_article_title=row["source_article_title"],
        )
        for row in rows
    ]


def upsert_evaluation_embedding(
    session: Session,
    eval_id: str,
    *,
    search_text: str,
    vector: list[float],
    model_id: str,
) -> None:
    if get_image_search_capability() != "pgvector":
        return
    vec_literal = "[" + ",".join(f"{v:.8f}" for v in vector) + "]"
    session.execute(
        text(
            """
            UPDATE image_relevance_evaluations
            SET search_text = :search_text,
                search_embedding = CAST(:qvec AS vector),
                embedding_model = :model_id,
                embedded_at = CURRENT_TIMESTAMP,
                embedding_last_error = NULL
            WHERE id = :eval_id
            """
        ),
        {
            "search_text": search_text,
            "qvec": vec_literal,
            "model_id": model_id,
            "eval_id": eval_id,
        },
    )
