"""Batch helpers for serializing article list and story read models."""
from __future__ import annotations

import os

from sqlalchemy.orm import Session, load_only

from src.db.models.ingestion import ArticleImage, IngestedArticle, Story
from src.utils.paths import to_data_url_path


_EDITORIAL_SCORE_TOTAL = getattr(IngestedArticle, "editorial_score_total", None)

ARTICLE_BRIEF_FIELDS = (
    IngestedArticle.id,
    IngestedArticle.source_id,
    IngestedArticle.title,
    IngestedArticle.summary,
    IngestedArticle.canonical_url,
    IngestedArticle.published_at,
    IngestedArticle.theme,
    IngestedArticle.status,
    IngestedArticle.cover_image_url,
    IngestedArticle.view_count,
    IngestedArticle.score_total,
    IngestedArticle.score_grade,
    *((_EDITORIAL_SCORE_TOTAL,) if _EDITORIAL_SCORE_TOTAL is not None else ()),
    IngestedArticle.score_breakdown_json,
    IngestedArticle.score_comment,
    IngestedArticle.scored_at,
    IngestedArticle.story_id,
    IngestedArticle.created_at,
    IngestedArticle.video_draft_generated_at,
    IngestedArticle.video_prep_at,
    IngestedArticle.video_prep_status_json,
    IngestedArticle.media_pipeline_status,
    IngestedArticle.generated_video_path,
    IngestedArticle.generated_cover_path,
)


def article_brief_load_option():
    """Load every field used by the brief serializer and reject hidden N+1 loads."""
    return load_only(*ARTICLE_BRIEF_FIELDS, raiseload=True)


def _chunks(values: list[str] | set[str], size: int = 500):
    items = list(dict.fromkeys(values))
    for start in range(0, len(items), size):
        yield items[start : start + size]


def load_articles_for_brief(session: Session, article_ids: list[str]) -> dict[str, IngestedArticle]:
    """Load article briefs in bounded IN queries for SQLite and PostgreSQL."""
    result: dict[str, IngestedArticle] = {}
    for chunk in _chunks(article_ids):
        result.update(
            {
                article.id: article
                for article in session.query(IngestedArticle)
                .options(article_brief_load_option())
                .filter(IngestedArticle.id.in_(chunk))
                .all()
            }
        )
    return result


def article_batch_read_mode() -> str:
    """Return ``off``, ``shadow`` or ``on`` for batched article metadata reads."""
    mode = os.getenv("AINEWS_ARTICLE_BATCH_READS", "on").strip().lower()
    return mode if mode in {"off", "shadow", "on"} else "on"


def load_article_image_info(
    session: Session, article_ids: list[str]
) -> dict[str, tuple[int, str | None]]:
    """Return image counts and the same first eligible cover used by the API."""
    if not article_ids:
        return {}

    rows = []
    for chunk in _chunks(article_ids):
        rows.extend(
            session.query(
                ArticleImage.article_id,
                ArticleImage.download_status,
                ArticleImage.local_path,
                ArticleImage.sort_order,
            )
            .filter(ArticleImage.article_id.in_(chunk))
            .order_by(ArticleImage.article_id, ArticleImage.sort_order)
            .all()
        )
    result: dict[str, tuple[int, str | None]] = {}
    cover_seen: set[str] = set()
    for article_id, status, path, _sort_order in rows:
        count, cover = result.get(article_id, (0, None))
        if (
            status == "ok"
            and path is not None
            and article_id not in cover_seen
        ):
            cover_seen.add(article_id)
            cover = to_data_url_path(path) if path else None
        result[article_id] = (count + 1, cover)
    return result


def load_story_primary_map(
    session: Session, story_ids: set[str]
) -> dict[str, str | None]:
    if not story_ids:
        return {}
    result: dict[str, str | None] = {}
    for chunk in _chunks(story_ids):
        rows = (
            session.query(Story.id, Story.primary_article_id)
            .filter(Story.id.in_(chunk))
            .all()
        )
        result.update({row.id: row.primary_article_id for row in rows})
    return result


def load_article_read_metadata(
    session: Session, articles: list[IngestedArticle]
) -> tuple[dict[str, tuple[int, str | None]], dict[str, str | None]]:
    if not articles:
        return {}, {}
    image_info = load_article_image_info(session, [article.id for article in articles])
    story_ids = {article.story_id for article in articles if article.story_id}
    return image_info, load_story_primary_map(session, story_ids)
