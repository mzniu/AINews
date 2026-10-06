"""Shared query builder for配图素材库 (image-assets API and video library tier)."""
from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

from services.industry.query_filter import apply_active_industry_filter, resolve_list_industry_id
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle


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
) -> Query:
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
    if min_score is not None:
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
