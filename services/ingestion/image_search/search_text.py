"""Stable text blobs for embedding documents and video queries."""
from __future__ import annotations

import json

from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle

_MAX_DOC_CHARS = 2000
_MAX_QUERY_CHARS = 1200


def build_search_text(
    *,
    article_title: str,
    caption: str | None,
    content_description: str | None,
) -> str:
    parts = [
        (article_title or "").strip(),
        (caption or "").strip(),
        (content_description or "").strip(),
    ]
    body = "\n".join(p for p in parts if p)
    return body[:_MAX_DOC_CHARS]


def build_search_text_from_eval(
    ev: ImageRelevanceEvaluation,
    article_title: str,
) -> str:
    return build_search_text(
        article_title=article_title,
        caption=ev.caption,
        content_description=ev.content_description,
    )


def _video_draft_main_line(article: IngestedArticle) -> str:
    raw = getattr(article, "video_draft_json", None)
    if not raw:
        return ""
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    for key in ("main_line1", "title", "main_title"):
        text = str(data.get(key) or "").strip()
        if text:
            return text[:256]
    return ""


def build_video_query_text(article: IngestedArticle) -> str:
    parts: list[str] = []
    title = (article.title or "").strip()
    if title:
        parts.append(title)
    main_line = _video_draft_main_line(article)
    if main_line and main_line != title:
        parts.append(main_line)
    summary = (getattr(article, "summary", None) or "").strip()
    if summary:
        parts.append(summary[:512])
    raw_keywords = getattr(article, "keywords_json", None) or "[]"
    try:
        keywords = json.loads(raw_keywords) if isinstance(raw_keywords, str) else raw_keywords
    except (TypeError, ValueError):
        keywords = []
    if isinstance(keywords, list):
        for item in keywords[:6]:
            text = str(item or "").strip()
            if text:
                parts.append(text)
    body = "\n".join(parts)
    return body[:_MAX_QUERY_CHARS]
