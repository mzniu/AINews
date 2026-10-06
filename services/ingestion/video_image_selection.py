"""Select A/B flash-video images: own article → same-topic pool → asset library."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy.orm import Session

from services.ingestion.image_asset_query import image_assets_query
from services.ingestion.bridge import (
    _image_entry,
    _story_merged_images,
    _title_search_tokens,
    _titles_are_same_topic,
    normalize_image_url,
)
from services.ingestion.image_dedupe import dedupe_image_entries
from services.ingestion.image_scorer import load_image_scoring_config
from services.ingestion.render_image_utils import is_renderable_local_image
from services.industry.query_filter import resolve_list_industry_id
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle, StoryArticle
from src.utils.paths import to_data_url_path

ALLOWED_GRADES = frozenset({"A", "B"})
GradeLetter = Literal["A", "B"]
TierName = Literal["own", "story", "library"]


@dataclass
class VideoImageSelectionResult:
    ok: bool
    images: list[dict[str, Any]] = field(default_factory=list)
    reason: str | None = None
    stats: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "images": self.images,
            "reason": self.reason,
            "stats": self.stats,
        }


def _grade_letter(value: str | None) -> str | None:
    g = str(value or "").strip().upper()
    return g if g in ALLOWED_GRADES else None


def _evaluation_entry(
    ev: ImageRelevanceEvaluation,
    *,
    source: str,
    selection_tier: TierName,
) -> dict[str, Any] | None:
    if _grade_letter(ev.relevance_grade) is None:
        return None
    if not ev.local_path or not is_renderable_local_image(ev.local_path):
        return None
    entry = _image_entry(
        ev.original_url,
        ev.local_path,
        source=source,
        source_type=ev.source_type,
        source_id=ev.source_id,
        evaluation=ev,
    )
    entry["selection_tier"] = selection_tier
    entry["selection_grade"] = ev.relevance_grade
    entry["auto_selected"] = True
    return entry


def _sort_pool(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(item: dict[str, Any]) -> tuple:
        score = item.get("relevance_score")
        rank = item.get("relevance_rank")
        return (
            -(float(score) if score is not None else -1.0),
            rank if rank is not None else 9999,
        )

    return sorted(images, key=key)


def _related_story_article_ids(session: Session, article: IngestedArticle) -> set[str]:
    ids: set[str] = set()
    if article.story_id:
        rows = (
            session.query(StoryArticle.article_id)
            .filter_by(story_id=article.story_id)
            .filter(StoryArticle.article_id != article.id)
            .all()
        )
        ids.update(row[0] for row in rows)
    return ids


def _title_related_article_ids(session: Session, article: IngestedArticle) -> set[str]:
    title = (article.title or "").strip()
    ids: set[str] = set()
    for token in _title_search_tokens(title):
        rows = (
            session.query(IngestedArticle)
            .filter(IngestedArticle.id != article.id)
            .filter(IngestedArticle.title.isnot(None))
            .filter(IngestedArticle.title.like(f"%{token}%"))
            .limit(20)
            .all()
        )
        for row in rows:
            if _titles_are_same_topic(row.title or "", title):
                ids.add(row.id)
    return ids


def _topic_related_article_ids(session: Session, article: IngestedArticle) -> set[str]:
    return _related_story_article_ids(session, article) | _title_related_article_ids(
        session, article
    )


def _own_grade_pool(session: Session, article_id: str, grade: GradeLetter) -> list[dict[str, Any]]:
    rows = (
        session.query(ImageRelevanceEvaluation)
        .filter_by(article_id=article_id, relevance_grade=grade)
        .order_by(ImageRelevanceEvaluation.relevance_score.desc().nullslast())
        .all()
    )
    out: list[dict[str, Any]] = []
    for row in rows:
        if row.source_type == "story_asset":
            continue
        entry = _evaluation_entry(row, source="article", selection_tier="own")
        if entry:
            out.append(entry)
    return out


def _story_grade_pool(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    include_story_images: bool,
) -> list[dict[str, Any]]:
    if not include_story_images:
        return []
    pooled: list[dict[str, Any]] = []
    rows = (
        session.query(ImageRelevanceEvaluation)
        .filter_by(article_id=article.id, relevance_grade=grade)
        .filter(ImageRelevanceEvaluation.source_type == "story_asset")
        .order_by(ImageRelevanceEvaluation.relevance_score.desc().nullslast())
        .all()
    )
    for row in rows:
        entry = _evaluation_entry(row, source="story_related", selection_tier="story")
        if entry:
            pooled.append(entry)

    related_ids = _topic_related_article_ids(session, article)
    if related_ids:
        sibling_rows = (
            session.query(ImageRelevanceEvaluation)
            .filter(ImageRelevanceEvaluation.article_id.in_(related_ids))
            .filter_by(relevance_grade=grade)
            .order_by(ImageRelevanceEvaluation.relevance_score.desc().nullslast())
            .all()
        )
        for row in sibling_rows:
            entry = _evaluation_entry(row, source="story_related", selection_tier="story")
            if entry:
                pooled.append(entry)

    if article.story_id:
        from services.ingestion.bridge import _load_evaluations

        evaluations = _load_evaluations(session, article.id)
        for item in _story_merged_images(
            session,
            article.story_id,
            exclude_article_id=article.id,
            evaluations=evaluations,
        ):
            g = _grade_letter(item.get("relevance_grade"))
            if g != grade:
                continue
            if not item.get("local_path"):
                continue
            tagged = dict(item)
            tagged["selection_tier"] = "story"
            tagged["auto_selected"] = True
            pooled.append(tagged)
    return _sort_pool(pooled)


def _video_selection_cfg() -> dict[str, Any]:
    cfg = load_image_scoring_config()
    block = cfg.get("video_selection") or {}
    return block if isinstance(block, dict) else {}


def _content_match_tokens(text: str) -> list[str]:
    """Significant tokens for library text-match (not URL)."""
    tokens: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"[\u4e00-\u9fff]{2,8}", text or ""):
        token = match.group(0)
        if token not in seen:
            seen.add(token)
            tokens.append(token)
    for match in re.finditer(r"[A-Za-z0-9][A-Za-z0-9._-]{2,}", text or ""):
        token = match.group(0).lower()
        if token not in seen:
            seen.add(token)
            tokens.append(token)
    return tokens


def _own_story_picked_count(picked: list[dict[str, Any]]) -> int:
    return sum(
        1
        for item in picked
        if item.get("selection_tier") in ("own", "story")
    )


def _library_search_phrases(article: IngestedArticle) -> list[str]:
    """Phrases passed as ``q`` to /image-assets (title + keywords), longest first."""
    phrases: list[str] = []
    title = (article.title or "").strip()
    if len(title) >= 4:
        phrases.append(title[:48])
    summary = (getattr(article, "summary", None) or "").strip()
    if len(summary) >= 8:
        phrases.append(summary[:64])
    for token in _title_search_tokens(title):
        if len(token) >= 4:
            phrases.append(token)
    raw_keywords = getattr(article, "keywords_json", None) or "[]"
    try:
        keywords = json.loads(raw_keywords) if isinstance(raw_keywords, str) else raw_keywords
    except (TypeError, ValueError):
        keywords = []
    if isinstance(keywords, list):
        for item in keywords[:4]:
            text = str(item or "").strip()
            if len(text) >= 4:
                phrases.append(text[:24])
    deduped: list[str] = []
    seen: set[str] = set()
    for phrase in phrases:
        key = phrase.strip()
        if key and key not in seen:
            seen.add(key)
            deduped.append(key)
    return deduped[:8]


def _library_phrase_hits_eval(
    phrase: str,
    ev: ImageRelevanceEvaluation,
    source_article_title: str,
    *,
    article_title: str,
    min_token_hits: int,
) -> bool:
    """Require phrase/tokens to hit source title or VL caption/description (not URL-only)."""
    needle = phrase.strip().lower()
    if len(needle) < 4:
        return False
    haystack = " ".join(
        str(part or "")
        for part in (
            source_article_title,
            ev.caption,
            ev.content_description,
            ev.verdict,
        )
    ).lower()
    if not haystack.strip():
        return False
    if needle in haystack:
        return True
    if article_title and source_article_title:
        if _titles_are_same_topic(article_title, source_article_title):
            phrase_tokens = _content_match_tokens(phrase)
            title_tokens = set(_content_match_tokens(source_article_title))
            if phrase_tokens and sum(1 for t in phrase_tokens if t in title_tokens) >= min(
                min_token_hits, len(phrase_tokens)
            ):
                return True
    phrase_tokens = _content_match_tokens(phrase)
    if not phrase_tokens:
        return False
    hits = sum(1 for token in phrase_tokens if token.lower() in haystack)
    if hits >= min_token_hits:
        return True
    if len(phrase_tokens) == 1 and len(phrase_tokens[0]) >= 4 and hits >= 1:
        return True
    return False


def _library_grade_pool_vector(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    industry_id: str | None,
    limit: int = 120,
) -> list[dict[str, Any]] | None:
    from services.ingestion.embedding_service import embed_query
    from services.ingestion.image_search.capability import get_image_search_capability
    from services.ingestion.image_search.config import load_image_search_config
    from services.ingestion.image_search.index import knn_image_evaluations
    from services.ingestion.image_search.search_text import build_video_query_text

    if get_image_search_capability() != "pgvector":
        return None

    query_text = build_video_query_text(article)
    query_vec = embed_query(query_text)
    if not query_vec:
        return None

    search_cfg = load_image_search_config().get("search") or {}
    knn_limit = int(search_cfg.get("knn_limit", 80))
    sel_cfg = _video_selection_cfg()
    library_min_score = sel_cfg.get("library_min_score")
    min_score = float(library_min_score) if library_min_score is not None else 68.0
    min_token_hits = max(1, int(sel_cfg.get("library_min_token_hits", 2)))
    article_title = (article.title or "").strip()

    hits = knn_image_evaluations(
        session,
        query_vec,
        industry_id=industry_id,
        grade=grade,
        exclude_article_id=article.id,
        limit=knn_limit,
        min_relevance_score=min_score,
    )
    pooled: list[dict[str, Any]] = []
    for hit in hits:
        ev = session.get(ImageRelevanceEvaluation, hit.eval_id)
        if ev is None:
            continue
        if not _library_phrase_hits_eval(
            query_text,
            ev,
            hit.source_article_title or "",
            article_title=article_title,
            min_token_hits=min_token_hits,
        ):
            continue
        entry = _evaluation_entry(ev, source="library", selection_tier="library")
        if not entry:
            continue
        entry["library_article_title"] = hit.source_article_title
        entry["library_search_mode"] = "vector"
        entry["library_cosine_distance"] = hit.cosine_distance
        pooled.append(entry)
    return _sort_pool(pooled)[:limit]


def _library_grade_pool(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    industry_id: str | None,
    limit: int = 120,
) -> list[dict[str, Any]]:
    """Search asset library via vector KNN or keyword query."""
    vector_hits = _library_grade_pool_vector(
        session,
        article,
        grade,
        industry_id=industry_id,
        limit=limit,
    )
    if vector_hits is not None:
        return vector_hits

    industry = industry_id or getattr(article, "industry_id", None) or resolve_list_industry_id(None)
    phrases = _library_search_phrases(article)
    if not phrases:
        return []

    sel_cfg = _video_selection_cfg()
    library_min_score = sel_cfg.get("library_min_score")
    min_score = float(library_min_score) if library_min_score is not None else None
    search_in_url = bool(sel_cfg.get("library_search_in_url", False))
    min_token_hits = max(1, int(sel_cfg.get("library_min_token_hits", 2)))

    ranked: dict[str, tuple[int, float, dict[str, Any]]] = {}
    per_phrase_limit = max(24, limit // max(len(phrases), 1))
    article_title = (article.title or "").strip()

    for phrase_idx, phrase in enumerate(phrases):
        query = image_assets_query(
            session,
            industry_id=industry,
            q=phrase,
            grade=grade,
            exclude_article_id=article.id,
            min_score=min_score,
            search_in_url=search_in_url,
        )
        rows = (
            query.order_by(ImageRelevanceEvaluation.relevance_score.desc().nullslast())
            .limit(per_phrase_limit)
            .all()
        )
        for ev, source_title in rows:
            if not _library_phrase_hits_eval(
                phrase,
                ev,
                source_title or "",
                article_title=article_title,
                min_token_hits=min_token_hits,
            ):
                continue
            entry = _evaluation_entry(ev, source="library", selection_tier="library")
            if not entry:
                continue
            entry["library_article_title"] = source_title
            entry["library_search_phrase"] = phrase
            score = float(ev.relevance_score or 0)
            prev = ranked.get(ev.id)
            if prev is None or phrase_idx < prev[0] or (
                phrase_idx == prev[0] and score > prev[1]
            ):
                ranked[ev.id] = (phrase_idx, score, entry)

    matched = [item[2] for item in sorted(ranked.values(), key=lambda t: (t[0], -t[1]))]
    return _sort_pool(matched)[:limit]


def _take_from_pool(
    pool: list[dict[str, Any]],
    *,
    picked: list[dict[str, Any]],
    seen_urls: set[str],
    max_count: int,
    stats: dict[str, int],
    stat_key: str,
) -> None:
    for item in pool:
        if len(picked) >= max_count:
            break
        url = normalize_image_url(str(item.get("url") or item.get("original_url") or ""))
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        tagged = dict(item)
        tagged["auto_selected"] = True
        picked.append(tagged)
        stats[stat_key] = stats.get(stat_key, 0) + 1


def _grade_pools_for_article(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    include_story_images: bool,
    industry_id: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    own_pool = _own_grade_pool(session, article.id, grade)
    story_pool = _story_grade_pool(
        session,
        article,
        grade,
        include_story_images=include_story_images,
    )
    library_pool = _library_grade_pool(
        session,
        article,
        grade,
        industry_id=industry_id,
    )
    return own_pool, story_pool, library_pool


def select_video_flash_images(
    session: Session,
    article: IngestedArticle,
    *,
    max_count: int = 5,
    min_count: int = 3,
    include_story_images: bool = True,
    industry_id: str | None = None,
    min_own_story_images: int | None = None,
) -> VideoImageSelectionResult:
    """Pick up to max_count images using A then B across own → story → library tiers."""
    max_n = max(1, int(max_count))
    min_n = min(max(1, int(min_count)), max_n)
    sel_cfg = _video_selection_cfg()
    if min_own_story_images is None:
        min_own_story_images = int(sel_cfg.get("min_own_story_images", 2))
    min_own_story = min(max(0, int(min_own_story_images)), max_n)
    stats: dict[str, int] = {}
    stats["min_own_story_images"] = min_own_story
    picked: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    pools_by_grade: dict[str, tuple[list, list, list]] = {}
    for grade in ("A", "B"):
        own_pool, story_pool, library_pool = _grade_pools_for_article(
            session,
            article,
            grade,
            include_story_images=include_story_images,
            industry_id=industry_id,
        )
        pools_by_grade[grade] = (own_pool, story_pool, library_pool)
        stats[f"available_{grade.lower()}_own"] = len(own_pool)
        stats[f"available_{grade.lower()}_story"] = len(story_pool)
        stats[f"available_{grade.lower()}_library"] = len(library_pool)

    def _fill_from_pools(
        *,
        use_library: bool,
        grade: GradeLetter,
    ) -> None:
        own_pool, story_pool, library_pool = pools_by_grade[grade]
        _take_from_pool(
            own_pool,
            picked=picked,
            seen_urls=seen_urls,
            max_count=max_n,
            stats=stats,
            stat_key=f"picked_{grade.lower()}_own",
        )
        _take_from_pool(
            story_pool,
            picked=picked,
            seen_urls=seen_urls,
            max_count=max_n,
            stats=stats,
            stat_key=f"picked_{grade.lower()}_story",
        )
        if use_library:
            _take_from_pool(
                library_pool,
                picked=picked,
                seen_urls=seen_urls,
                max_count=max_n,
                stats=stats,
                stat_key=f"picked_{grade.lower()}_library",
            )

    for grade in ("A", "B"):
        _fill_from_pools(use_library=False, grade=grade)
        if _own_story_picked_count(picked) >= min_own_story or len(picked) >= max_n:
            break

    for grade in ("A", "B"):
        _fill_from_pools(use_library=True, grade=grade)

    picked = dedupe_image_entries(picked, config=load_image_scoring_config())[:max_n]
    ab_only = [
        img
        for img in picked
        if _grade_letter(img.get("relevance_grade") or img.get("selection_grade")) in ALLOWED_GRADES
    ]

    stats["picked_total"] = len(ab_only)
    stats["picked_own_story"] = _own_story_picked_count(ab_only)
    stats["target_count"] = max_n
    stats["min_count"] = min_n

    if not ab_only:
        reason = (
            "无法制作视频：未找到任何 B 级及以上（A/B）可渲染配图。"
            "已按顺序检索：本文章配图 → 同题库（同题聚类/标题相近）→ 配图素材库；"
            "C/D 级配图不会用于成片。"
        )
        return VideoImageSelectionResult(ok=False, images=[], reason=reason, stats=stats)

    if len(ab_only) < min_n:
        reason = (
            f"无法制作视频：仅找到 {len(ab_only)} 张 B 级及以上配图，少于成片所需 {min_n} 张。"
            f"（最多 {max_n} 张；已检索本文章、同题库与配图素材库，未使用 C/D 级。）"
        )
        return VideoImageSelectionResult(ok=False, images=ab_only, reason=reason, stats=stats)

    for img in ab_only:
        path = img.get("local_path")
        if path and not str(path).startswith("/"):
            img["local_path"] = to_data_url_path(path)

    return VideoImageSelectionResult(ok=True, images=ab_only, reason=None, stats=stats)
