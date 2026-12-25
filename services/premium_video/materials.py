"""Build the story material pack for one premium job."""
from __future__ import annotations

from sqlalchemy.orm import Session

from services.knowledge_graph.related import related_stories
from services.premium_video.watermark import inspect_path
from src.db.models.ingestion import (
    ArticleImage,
    ImageRelevanceEvaluation,
    IngestedArticle,
    Story,
    StoryArticle,
)

ARTICLE_CHAR_CAP = 8000
STORY_CHAR_CAP = 40000


def normalize_image_url(url: str | None) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    return raw.split("?", 1)[0].rstrip("/").lower()


def _body(article: IngestedArticle) -> str:
    return article.content_text or article.summary or ""


def _clip(text: str) -> tuple[str, bool]:
    if len(text) <= ARTICLE_CHAR_CAP:
        return text, False
    return text[:ARTICLE_CHAR_CAP], True


def build_story_pack(session: Session, entry_article_id: str, *, renderable=None) -> dict:
    is_renderable = renderable or (lambda _path: True)
    entry = session.get(IngestedArticle, entry_article_id)
    if entry is None:
        raise ValueError("稿件不存在")
    story = session.get(Story, entry.story_id) if entry.story_id else None
    links = []
    if story is not None:
        links = session.query(StoryArticle).filter_by(story_id=story.id).all()
    by_id = {link.article_id: link for link in links}
    article_ids = list(by_id) or [entry.id]
    if entry.id not in article_ids:
        article_ids.insert(0, entry.id)
    articles = {
        row.id: row
        for row in session.query(IngestedArticle).filter(IngestedArticle.id.in_(article_ids)).all()
    }
    primary_id = story.primary_article_id if story is not None else None

    def sort_key(article_id: str) -> tuple:
        if article_id == entry.id:
            return (0, 0.0, article_id)
        if article_id == primary_id:
            return (1, 0.0, article_id)
        score = by_id[article_id].similarity_score if article_id in by_id else 0.0
        return (2, -float(score or 0.0), article_id)

    ordered = sorted(articles, key=sort_key)
    packed: list[dict] = []
    used = 0
    protected = {entry.id}
    if primary_id:
        protected.add(primary_id)
    for article_id in ordered:
        raw = _body(articles[article_id])
        text, truncated = _clip(raw)
        must = article_id in protected
        if not must and used + len(text) > STORY_CHAR_CAP:
            packed.append(_article_row(articles[article_id], by_id, raw, "", False, truncated))
            continue
        packed.append(_article_row(articles[article_id], by_id, raw, text, True, truncated))
        used += len(text)
    images = _images(session, [row["id"] for row in packed if row["loaded"]], is_renderable)
    return {
        "story_id": story.id if story is not None else None,
        "entry_article_id": entry.id,
        "primary_article_id": primary_id,
        "articles": packed,
        "images": images,
        "char_count": used,
        "has_body": any(row["raw_text"] for row in packed),
        "related": [],
        "related_excluded": False,
    }


def _article_row(article, links, raw, text, loaded, truncated) -> dict:
    link = links.get(article.id)
    return {
        "id": article.id,
        "title": article.title or "",
        "source_url": article.canonical_url or "",
        "raw_text": raw,
        "text": text if loaded else "",
        "truncated": bool(truncated and loaded),
        "loaded": loaded,
        "similarity": float(link.similarity_score) if link is not None else 0.0,
        "open_error": "",
    }


def _images(session: Session, article_ids: list[str], is_renderable) -> list[dict]:
    if not article_ids:
        return []
    rows = (
        session.query(ArticleImage)
        .filter(ArticleImage.article_id.in_(article_ids), ArticleImage.download_status == "ok")
        .all()
    )
    articles = {
        row.id: row
        for row in session.query(IngestedArticle).filter(IngestedArticle.id.in_(article_ids)).all()
    }
    order = {article_id: index for index, article_id in enumerate(article_ids)}
    rows.sort(key=lambda image: (order.get(image.article_id, 999), image.sort_order, image.id))
    evals = {
        row.source_id: row
        for row in session.query(ImageRelevanceEvaluation)
        .filter(ImageRelevanceEvaluation.source_type == "article_image")
        .all()
        if row.source_id
    }
    seen: set[str] = set()
    images: list[dict] = []
    for image in rows:
        if not image.local_path or not is_renderable(image.local_path):
            continue
        key = image.content_sha256 or normalize_image_url(image.original_url)
        if not key or key in seen:
            continue
        seen.add(key)
        evaluation = evals.get(image.id)
        description = ""
        score = None
        if evaluation is not None:
            description = evaluation.content_description or evaluation.caption or ""
            score = evaluation.relevance_score
        images.append({
            "id": image.id,
            "article_id": image.article_id,
            "source_title": str(getattr(articles.get(image.article_id), "title", "") or ""),
            "source_url": str(getattr(articles.get(image.article_id), "canonical_url", "") or ""),
            "score": score,
            "description": description,
            **inspect_path(image.local_path),
        })
    return images


RELATED_CHAR_CAP = 20000


def attach_related(session: Session, pack: dict, *, enabled: bool, related_topics: bool) -> dict:
    if not enabled or not related_topics:
        return {**pack, "related": []}
    loaded_ids = [row["id"] for row in pack.get("articles") or [] if row.get("loaded")]
    found = related_stories(session, article_ids=loaded_ids)
    related = []
    used = 0
    for index, row in enumerate(found):
        story = session.get(Story, row["story_id"])
        primary = session.get(IngestedArticle, story.primary_article_id) if story and story.primary_article_id else None
        raw = (primary.content_text or primary.summary or "") if primary is not None else ""
        text, truncated = _clip(raw)
        item = {
            "story_id": row["story_id"],
            "title": row["title"],
            "reason": row["reason"],
            "direct": row["direct"],
            "loaded": False,
            "text": "",
            "truncated": False,
        }
        if index >= 3 or used >= RELATED_CHAR_CAP:
            related.append(item)
            continue
        room = RELATED_CHAR_CAP - used
        if len(text) > room:
            text = text[:room]
            truncated = True
        if text and room > 0:
            item["loaded"] = True
            item["text"] = text
            item["truncated"] = truncated
            used += len(text)
        related.append(item)
    return {**pack, "related": related}


def open_article(pack: dict, article_id: str) -> dict:
    articles = [dict(row) for row in pack["articles"]]
    target = next((row for row in articles if row["id"] == article_id), None)
    if target is None:
        raise ValueError("篇目不在同题索引里")
    if target["loaded"]:
        return {**pack, "articles": articles}
    protected = {pack["entry_article_id"]}
    if pack.get("primary_article_id"):
        protected.add(pack["primary_article_id"])
    text, truncated = _clip(target["raw_text"])

    def loaded_chars() -> int:
        return sum(len(row["text"]) for row in articles if row["loaded"])

    while loaded_chars() + len(text) > STORY_CHAR_CAP:
        optional = [
            row for row in articles
            if row["loaded"] and row["id"] not in protected
        ]
        if not optional:
            target["open_error"] = "装入后仍超过 40000 字"
            return {**pack, "articles": articles, "char_count": loaded_chars()}
        optional.sort(key=lambda row: (row["similarity"], row["id"]))
        drop = optional[0]
        drop["loaded"] = False
        drop["text"] = ""
        drop["truncated"] = False
    target["loaded"] = True
    target["text"] = text
    target["truncated"] = truncated
    target["open_error"] = ""
    return {**pack, "articles": articles, "char_count": loaded_chars()}
