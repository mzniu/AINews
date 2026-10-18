"""Shared query builder for配图素材库 (image-assets API and video library tier)."""
from __future__ import annotations

from sqlalchemy import cast, func, or_
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Query, Session

from services.industry.query_filter import apply_active_industry_filter, resolve_list_industry_id
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle


def frame_verdict_expr(dialect_name: str):
    """Top-level breakdown_json.frame_verdict. PostgreSQL uses jsonb; other dialects use json_extract."""
    if dialect_name == "postgresql":
        return cast(ImageRelevanceEvaluation.breakdown_json, JSONB)["frame_verdict"].as_string()
    return func.json_extract(ImageRelevanceEvaluation.breakdown_json, "$.frame_verdict")


def image_assets_query(
    db: Session,
    *,
    industry_id: str | None,
    q: str | None = None,
    grade: str | None = None,
    article_id: str | None = None,
    min_score: float | None = None,
    exclude_article_id: str | None = None,
    search_in_url: bool = True,
    admit_by_verdict: bool = False,
) -> Query:
    if admit_by_verdict and min_score is None:
        raise ValueError("admit_by_verdict requires min_score")
    query = db.query(ImageRelevanceEvaluation, IngestedArticle.title).join(
        IngestedArticle,
        ImageRelevanceEvaluation.article_id == IngestedArticle.id,
    )
    query = apply_active_industry_filter(
        query,
        IngestedArticle,
        resolve_list_industry_id(industry_id),
    )
    if article_id:
        query = query.filter(ImageRelevanceEvaluation.article_id == article_id)
    if exclude_article_id:
        query = query.filter(ImageRelevanceEvaluation.article_id != exclude_article_id)
    if grade:
        query = query.filter(ImageRelevanceEvaluation.relevance_grade == grade.upper())
    if admit_by_verdict:
        verdict = frame_verdict_expr(db.get_bind().dialect.name)
        query = query.filter(
            verdict.is_distinct_from("weak_for_spread"),
            or_(
                verdict.in_(("readable", "fixable")),
                ImageRelevanceEvaluation.relevance_score >= float(min_score),
            ),
        )
    elif min_score is not None:
        query = query.filter(ImageRelevanceEvaluation.relevance_score >= min_score)
    if q:
        like = f"%{q.strip()}%"
        text_filters = [
            IngestedArticle.title.like(like),
            ImageRelevanceEvaluation.caption.like(like),
            ImageRelevanceEvaluation.content_description.like(like),
            ImageRelevanceEvaluation.verdict.like(like),
        ]
        if search_in_url:
            text_filters.append(ImageRelevanceEvaluation.original_url.like(like))
        query = query.filter(or_(*text_filters))
    return query
