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
from services.ingestion.library_diversity import apply_library_diversity
from services.ingestion.library_image_usage import recent_library_eval_ids
from services.ingestion.render_keyword import SKIP_KEYWORDS
from services.ingestion.library_image_ranking import (
    library_admit_by_verdict,
    library_min_relevance_score,
    library_phrase_required,
    max_cosine_distance,
    resolve_library_sort_mode,
    resolve_min_cosine,
    sort_library_pool,
)
from services.ingestion.render_image_utils import is_renderable_local_image
from services.industry.query_filter import resolve_list_industry_id
from src.db.models.ingestion import (
    ArticleImage,
    ImageRelevanceEvaluation,
    IngestedArticle,
    StoryClusterFeedback,
    StoryArticle,
    StoryAsset,
)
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


def _resolve_evaluation_local_path(
    session: Session,
    ev: ImageRelevanceEvaluation,
    *,
    article_images: dict[str, ArticleImage] | None = None,
) -> str | None:
    """Prefer evaluation path; fall back to ArticleImage / story asset like cover picker."""
    candidates: list[str | None] = [ev.local_path]
    if ev.source_type == "article_image":
        row = (
            article_images.get(ev.source_id)
            if article_images is not None
            else session.get(ArticleImage, ev.source_id)
        )
        if row and row.download_status == "ok" and row.local_path:
            candidates.append(row.local_path)
    elif ev.source_type == "story_asset":
        asset = session.get(StoryAsset, ev.source_id)
        if asset:
            try:
                payload = json.loads(asset.payload_json or "{}")
            except json.JSONDecodeError:
                payload = {}
            local_path = payload.get("local_path")
            if local_path:
                candidates.append(str(local_path).strip())
    for path in candidates:
        if path and is_renderable_local_image(path):
            return path
    return None


def _ab_skip_diagnostics(
    session: Session,
    article_id: str,
) -> dict[str, int]:
    article_images = {
        row.id: row
        for row in session.query(ArticleImage).filter_by(article_id=article_id).all()
    }
    stats = {
        "ab_graded_own": 0,
        "skipped_no_renderable_path": 0,
    }
    for row in session.query(ImageRelevanceEvaluation).filter_by(article_id=article_id):
        if row.source_type == "story_asset":
            continue
        if _grade_letter(row.relevance_grade) is None:
            continue
        stats["ab_graded_own"] += 1
        if not _resolve_evaluation_local_path(session, row, article_images=article_images):
            stats["skipped_no_renderable_path"] += 1
    return stats


def _evaluation_entry(
    session: Session,
    ev: ImageRelevanceEvaluation,
    *,
    source: str,
    selection_tier: TierName,
    article_images: dict[str, ArticleImage] | None = None,
) -> dict[str, Any] | None:
    if _grade_letter(ev.relevance_grade) is None:
        return None
    local_path = _resolve_evaluation_local_path(session, ev, article_images=article_images)
    if not local_path:
        return None
    entry = _image_entry(
        ev.original_url,
        local_path,
        source=source,
        source_type=ev.source_type,
        source_id=ev.source_id,
        evaluation=ev,
    )
    entry["selection_tier"] = selection_tier
    entry["selection_grade"] = ev.relevance_grade
    entry["evaluation_id"] = ev.id
    entry["library_source_article_id"] = ev.article_id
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
            .join(IngestedArticle, IngestedArticle.id == StoryArticle.article_id)
            .filter(StoryArticle.story_id == article.story_id)
            .filter(StoryArticle.article_id != article.id)
            .filter(IngestedArticle.story_id == StoryArticle.story_id)
            .all()
        )
        ids.update(row[0] for row in rows)
    return ids


def _title_related_article_ids(session: Session, article: IngestedArticle) -> set[str]:
    title = (article.title or "").strip()
    ids: set[str] = set()
    excluded_article_ids = set()
    excluded_story_ids = set()
    if article.story_id:
        excluded_article_ids = {
            row[0]
            for row in session.query(StoryClusterFeedback.separated_article_id)
            .filter(
                StoryClusterFeedback.active.is_(True),
                StoryClusterFeedback.story_id == article.story_id,
            )
            .all()
        }
    excluded_story_ids = {
        row[0]
        for row in session.query(StoryClusterFeedback.story_id)
        .filter(
            StoryClusterFeedback.active.is_(True),
            StoryClusterFeedback.separated_article_id == article.id,
        )
        .all()
    }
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
            if row.id in excluded_article_ids or row.story_id in excluded_story_ids:
                continue
            if _titles_are_same_topic(row.title or "", title):
                ids.add(row.id)
    return ids


def _topic_related_article_ids(session: Session, article: IngestedArticle) -> set[str]:
    return _related_story_article_ids(session, article) | _title_related_article_ids(
        session, article
    )


def _own_grade_pool(session: Session, article_id: str, grade: GradeLetter) -> list[dict[str, Any]]:
    article_images = {
        row.id: row
        for row in session.query(ArticleImage).filter_by(article_id=article_id).all()
    }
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
        entry = _evaluation_entry(
            session,
            row,
            source="article",
            selection_tier="own",
            article_images=article_images,
        )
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
        entry = _evaluation_entry(session, row, source="story_related", selection_tier="story")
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
            entry = _evaluation_entry(session, row, source="story_related", selection_tier="story")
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


_GENERIC_LIBRARY_TERMS = frozenset(
    {
        "ai",
        "人工智能",
        "智能",
        "科技",
        "技术",
        "公司",
        "企业",
        "行业",
        "市场",
        "发布",
        "最新",
        "快讯",
        "资讯",
        "大模型",
        "机器学习",
        "深度学习",
        "算力",
        "芯片",
        "机器人",
        "今天",
        "我们",
        "一个",
        "这个",
        "什么",
        "如何",
        "可以",
        "已经",
        "没有",
        "不是",
        "以及",
        "进行",
        "通过",
        "对于",
        "关于",
        "因为",
        "所以",
        "如果",
        "但是",
        "而且",
        "或者",
    }
    | {item.lower() for item in SKIP_KEYWORDS}
)
_VECTOR_NEAREST_FALLBACK = 12


def _is_generic_library_term(token: str) -> bool:
    text = token.strip()
    if not text:
        return True
    return text.lower() in _GENERIC_LIBRARY_TERMS or text in SKIP_KEYWORDS


def _library_topic_candidates(text: str) -> list[tuple[str, bool]]:
    """Whole title/summary segments first, then shorter interior windows."""
    found: list[tuple[str, bool]] = []
    for match in re.finditer(r"[\u4e00-\u9fff]+|[A-Za-z][A-Za-z0-9._-]*", text or ""):
        raw = match.group(0)
        if re.match(r"^[A-Za-z]", raw):
            if len(raw) >= 3 and not _is_generic_library_term(raw):
                found.append((raw, True))
            continue
        if 2 <= len(raw) <= 6 and not _is_generic_library_term(raw):
            found.append((raw, True))
        for size in (4, 3, 2):
            if len(raw) <= size:
                continue
            for piece in (raw[:size], raw[-size:]):
                if _is_generic_library_term(piece):
                    continue
                found.append((piece, False))
    return found


def _library_search_phrases(article: IngestedArticle) -> list[str]:
    """Distinctive title/summary terms. Industry labels such as 人工智能 are skipped."""
    candidates: list[tuple[str, bool]] = []
    candidates.extend(_library_topic_candidates(article.title or ""))
    candidates.extend(_library_topic_candidates(getattr(article, "summary", None) or ""))
    raw_keywords = getattr(article, "keywords_json", None) or "[]"
    try:
        keywords = json.loads(raw_keywords) if isinstance(raw_keywords, str) else raw_keywords
    except (TypeError, ValueError):
        keywords = []
    if isinstance(keywords, list):
        for item in keywords[:6]:
            text = str(item or "").strip()[:24]
            if len(text) >= 2 and not _is_generic_library_term(text):
                candidates.append((text, True))
    ranked = sorted(
        enumerate(candidates),
        key=lambda row: (0 if row[1][1] else 1, -len(row[1][0]), row[0]),
    )
    phrases: list[str] = []
    seen: set[str] = set()
    for _index, (token, _whole) in ranked:
        key = token.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        phrases.append(key)
        if len(phrases) >= 12:
            break
    return phrases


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


def _recent_library_ids(session: Session, sel_cfg: dict[str, Any]) -> tuple[set[str], bool]:
    try:
        cooldown_days = int(sel_cfg.get("library_usage_cooldown_days", 7))
    except (TypeError, ValueError):
        cooldown_days = 7
    hard = bool(sel_cfg.get("library_usage_hard_exclude", False))
    if cooldown_days <= 0:
        return set(), hard
    found = recent_library_eval_ids(session, cooldown_days=cooldown_days)
    return found, hard


def _library_rows_fresh_first(query, *, recent: set[str], hard_exclude: bool, limit: int):
    """Drop recently used evals before the score LIMIT so cooldown can see the next images."""
    order = ImageRelevanceEvaluation.relevance_score.desc().nullslast()
    if not recent:
        return query.order_by(order).limit(limit).all()
    fresh = (
        query.filter(~ImageRelevanceEvaluation.id.in_(recent))
        .order_by(order)
        .limit(limit)
        .all()
    )
    if fresh or hard_exclude:
        return fresh
    return (
        query.filter(ImageRelevanceEvaluation.id.in_(recent))
        .order_by(order)
        .limit(limit)
        .all()
    )


def _prefer_fresh_hits(hits: list[Any], recent: set[str], *, hard: bool) -> list[Any]:
    if not recent:
        return hits
    fresh = [hit for hit in hits if getattr(hit, "eval_id", None) not in recent]
    if fresh or hard:
        return fresh
    return hits


def _finalize_library_pool(
    pooled: list[dict[str, Any]],
    *,
    session: Session,
    sel_cfg: dict[str, Any],
    limit: int,
) -> list[dict[str, Any]]:
    mode = resolve_library_sort_mode(sel_cfg)
    dedupe_cfg = load_image_scoring_config().get("dedupe") or {}
    try:
        dedupe_threshold = float(dedupe_cfg.get("similarity_threshold", 0.82))
    except (TypeError, ValueError):
        dedupe_threshold = 0.82
    ordered = sort_library_pool(pooled, mode=mode)
    ordered = apply_library_diversity(
        session,
        ordered,
        sel_cfg=sel_cfg,
        dedupe_threshold=dedupe_threshold,
    )
    return ordered[:limit]


def _library_grade_pool_vector(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    industry_id: str | None,
    limit: int = 120,
    library_trace: dict[str, Any] | None = None,
    query_text: str | None = None,
    apply_phrase_filter: bool | None = None,
) -> list[dict[str, Any]] | None:
    from services.ingestion.embedding_service import embed_query
    from services.ingestion.image_search.capability import get_image_search_capability
    from services.ingestion.image_search.config import load_image_search_config
    from services.ingestion.image_search.index import knn_image_evaluations
    from services.ingestion.image_search.search_text import build_video_query_text

    if get_image_search_capability() != "pgvector":
        return None

    query_text = (query_text or "").strip() or build_video_query_text(article)
    query_vec = embed_query(query_text)
    if not query_vec:
        return None

    search_cfg = load_image_search_config().get("search") or {}
    knn_limit = int(search_cfg.get("knn_limit", 80))
    sel_cfg = _video_selection_cfg()
    min_score = library_min_relevance_score(sel_cfg)
    admit = library_admit_by_verdict(sel_cfg)
    min_token_hits = max(1, int(sel_cfg.get("library_min_token_hits", 2)))
    phrase_required = (
        library_phrase_required(sel_cfg)
        if apply_phrase_filter is None
        else bool(apply_phrase_filter)
    )
    max_dist = max_cosine_distance(resolve_min_cosine(sel_cfg, search_cfg))
    article_title = (article.title or "").strip()
    trace_prefix = f"{grade.lower()}_vector"

    hits = knn_image_evaluations(
        session,
        query_vec,
        industry_id=industry_id,
        grade=grade,
        exclude_article_id=article.id,
        limit=knn_limit,
        min_relevance_score=min_score,
        admit_by_verdict=admit,
    )
    if library_trace is not None:
        library_trace[f"{trace_prefix}_knn"] = len(hits)
    passed = [
        hit
        for hit in hits
        if max_dist is None or hit.cosine_distance <= max_dist
    ]
    nearest_fallback = False
    chosen = passed
    if not chosen and hits:
        chosen = sorted(hits, key=lambda hit: hit.cosine_distance)[:_VECTOR_NEAREST_FALLBACK]
        nearest_fallback = True
    recent, hard_exclude = _recent_library_ids(session, sel_cfg)
    chosen = _prefer_fresh_hits(chosen, recent, hard=hard_exclude)
    pooled: list[dict[str, Any]] = []
    after_phrase = 0
    for hit in chosen:
        ev = session.get(ImageRelevanceEvaluation, hit.eval_id)
        if ev is None:
            continue
        if phrase_required and not _library_phrase_hits_eval(
            query_text,
            ev,
            hit.source_article_title or "",
            article_title=article_title,
            min_token_hits=min_token_hits,
        ):
            continue
        after_phrase += 1
        entry = _evaluation_entry(session, ev, source="library", selection_tier="library")
        if not entry:
            continue
        entry["library_article_title"] = hit.source_article_title
        entry["library_search_mode"] = "vector"
        entry["library_cosine_distance"] = hit.cosine_distance
        pooled.append(entry)
    if library_trace is not None:
        library_trace[f"{trace_prefix}_after_cosine"] = len(passed)
        library_trace[f"{trace_prefix}_after_phrase"] = after_phrase
        library_trace[f"{trace_prefix}_pooled"] = len(pooled)
        library_trace["library_sort_mode"] = resolve_library_sort_mode(sel_cfg)
        if nearest_fallback and pooled:
            library_trace[f"{trace_prefix}_nearest_fallback"] = len(pooled)
    return _finalize_library_pool(pooled, session=session, sel_cfg=sel_cfg, limit=limit)


def _library_grade_pool(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    industry_id: str | None,
    limit: int = 120,
    library_trace: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Search asset library via vector KNN; keyword only if vector is unavailable."""
    vector_hits = _library_grade_pool_vector(
        session,
        article,
        grade,
        industry_id=industry_id,
        limit=limit,
        library_trace=library_trace,
    )
    if vector_hits:
        return vector_hits
    if vector_hits is not None and library_trace is not None:
        library_trace[f"{grade.lower()}_vector_empty_fallback"] = True

    industry = industry_id or getattr(article, "industry_id", None) or resolve_list_industry_id(None)
    phrases = [
        p
        for p in _library_search_phrases(article)
        if not _is_generic_library_term(p)
    ]
    if library_trace is not None:
        library_trace[f"{grade.lower()}_keyword_phrases"] = len(phrases)
    if not phrases:
        return []

    sel_cfg = _video_selection_cfg()
    min_score = library_min_relevance_score(sel_cfg)
    search_in_url = bool(sel_cfg.get("library_search_in_url", False))
    min_token_hits = max(1, int(sel_cfg.get("library_min_token_hits", 2)))
    phrase_required = library_phrase_required(sel_cfg)
    trace_prefix = f"{grade.lower()}_keyword"

    ranked: dict[str, tuple[int, float, dict[str, Any]]] = {}
    per_phrase_limit = max(24, limit // max(len(phrases), 1))
    article_title = (article.title or "").strip()
    recent, hard_exclude = _recent_library_ids(session, sel_cfg)

    for phrase_idx, phrase in enumerate(phrases):
        if _is_generic_library_term(phrase):
            continue
        query = image_assets_query(
            session,
            industry_id=industry,
            q=phrase,
            grade=grade,
            exclude_article_id=article.id,
            min_score=min_score,
            admit_by_verdict=library_admit_by_verdict(sel_cfg),
            search_in_url=search_in_url,
        )
        rows = _library_rows_fresh_first(
            query,
            recent=recent,
            hard_exclude=hard_exclude,
            limit=per_phrase_limit,
        )
        for ev, source_title in rows:
            if phrase_required and not _library_phrase_hits_eval(
                phrase,
                ev,
                source_title or "",
                article_title=article_title,
                min_token_hits=min_token_hits,
            ):
                continue
            entry = _evaluation_entry(session, ev, source="library", selection_tier="library")
            if not entry:
                continue
            entry["library_article_title"] = source_title
            entry["library_search_phrase"] = phrase
            entry["library_phrase_rank"] = phrase_idx
            entry["library_search_mode"] = "keyword"
            score = float(ev.relevance_score or 0)
            prev = ranked.get(ev.id)
            if prev is None or phrase_idx < prev[0] or (
                phrase_idx == prev[0] and score > prev[1]
            ):
                ranked[ev.id] = (phrase_idx, score, entry)

    matched = [item[2] for item in ranked.values()]
    if library_trace is not None:
        library_trace[f"{trace_prefix}_matched"] = len(matched)
        library_trace["library_sort_mode"] = resolve_library_sort_mode(sel_cfg)
    return _finalize_library_pool(matched, session=session, sel_cfg=sel_cfg, limit=limit)


def _take_from_pool(
    pool: list[dict[str, Any]],
    *,
    picked: list[dict[str, Any]],
    seen_urls: set[str],
    max_count: int,
    stats: dict[str, int],
    stat_key: str,
    library_source_counts: dict[str, int] | None = None,
    max_per_source_article: int = 0,
) -> None:
    for item in pool:
        if len(picked) >= max_count:
            break
        if (
            stat_key.endswith("_library")
            and max_per_source_article > 0
            and library_source_counts is not None
        ):
            source_article = str(item.get("library_source_article_id") or "").strip()
            if source_article and library_source_counts.get(source_article, 0) >= max_per_source_article:
                continue
        url = normalize_image_url(str(item.get("url") or item.get("original_url") or ""))
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        tagged = dict(item)
        tagged["auto_selected"] = True
        picked.append(tagged)
        stats[stat_key] = stats.get(stat_key, 0) + 1
        if stat_key.endswith("_library") and library_source_counts is not None:
            source_article = str(item.get("library_source_article_id") or "").strip()
            if source_article:
                library_source_counts[source_article] = (
                    library_source_counts.get(source_article, 0) + 1
                )


def _grade_pools_for_article(
    session: Session,
    article: IngestedArticle,
    grade: GradeLetter,
    *,
    include_story_images: bool,
    include_asset_library: bool,
    industry_id: str | None,
    library_trace: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    own_pool = _own_grade_pool(session, article.id, grade)
    story_pool = _story_grade_pool(
        session,
        article,
        grade,
        include_story_images=include_story_images,
    )
    if include_asset_library:
        library_pool = _library_grade_pool(
            session,
            article,
            grade,
            industry_id=industry_id,
            library_trace=library_trace,
        )
    else:
        library_pool = []
    return own_pool, story_pool, library_pool


def _first_library_for_query(
    session: Session,
    article: IngestedArticle,
    query: str,
    grade: GradeLetter,
    *,
    seen_urls: set[str],
    industry_id: str | None,
) -> dict[str, Any] | None:
    phrase = (query or "").strip()[:48]
    if len(phrase) < 2:
        return None
    vector_hits = _library_grade_pool_vector(
        session,
        article,
        grade,
        industry_id=industry_id,
        limit=24,
        query_text=query.strip(),
        apply_phrase_filter=False,
    )
    if vector_hits:
        for entry in vector_hits:
            url = normalize_image_url(str(entry.get("url") or entry.get("original_url") or ""))
            if url and url in seen_urls:
                continue
            entry["library_search_phrase"] = phrase
            entry["library_search_mode"] = "vector"
            return entry
    industry = industry_id or getattr(article, "industry_id", None) or resolve_list_industry_id(None)
    sel_cfg = _video_selection_cfg()
    min_score = library_min_relevance_score(sel_cfg)
    recent, hard_exclude = _recent_library_ids(session, sel_cfg)
    rows = _library_rows_fresh_first(
        image_assets_query(
            session,
            industry_id=industry,
            q=phrase,
            grade=grade,
            exclude_article_id=article.id,
            min_score=min_score,
            admit_by_verdict=library_admit_by_verdict(sel_cfg),
            search_in_url=False,
        ),
        recent=recent,
        hard_exclude=hard_exclude,
        limit=24,
    )
    for ev, source_title in rows:
        entry = _evaluation_entry(session, ev, source="library", selection_tier="library")
        if not entry:
            continue
        url = normalize_image_url(str(entry.get("url") or entry.get("original_url") or ""))
        if url and url in seen_urls:
            continue
        entry["library_article_title"] = source_title
        entry["library_search_phrase"] = phrase
        entry["library_search_mode"] = "slot_query"
        return entry
    return None


def poster_visuals(session: Session, article_id: str) -> list[dict[str, str]]:
    """Expose a bounded list of descriptions, never paths or image URLs, to the copy model."""
    if session is None or not article_id:
        return []
    ev = ImageRelevanceEvaluation
    rows = (
        session.query(ev.source_id, ev.caption, ev.content_description)
        .filter(ev.article_id == article_id, ev.source_type == "article_image", ev.relevance_grade.in_(("A", "B")))
        .order_by(ev.relevance_grade, ev.relevance_score.desc().nullslast(), ev.source_id)
        .limit(16)
    )
    return [
        {"source_id": source_id, "caption": str(caption or description)[:110]}
        for source_id, caption, description in rows if source_id and (caption or description)
    ]


def _poster_match(image: dict[str, Any], headline: str) -> float:
    """Prefer evidence for the specific headline over a generic high-scoring shot."""
    caption = str(image.get("caption") or "") + " " + str(image.get("intended_message") or "")
    terms = set(re.findall(r"[a-z][a-z0-9_-]{1,}|\d+(?:\.\d+)?%", headline.lower()))
    terms.discard("ai")
    tokens = set(re.findall(r"[a-z][a-z0-9_-]{1,}|\d+(?:\.\d+)?%", caption.lower()))
    shared = set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", headline))
    shared -= {"生成", "可以", "发布", "使用", "已经", "一个", "他们", "公司", "技术"}
    return 4 * len(terms & tokens) + sum(pair in caption for pair in shared)


def rank_poster_images(
    images: list[dict[str, Any]], copy: dict[str, Any], *, min_count: int, max_count: int,
) -> list[dict[str, Any]]:
    """Pick a compact sequence from already vetted candidates. Never insert a model-provided path."""
    preferred = {key: i for i, key in enumerate(copy.get("shot_ids") or []) if isinstance(key, str)}
    headline = " ".join(copy.get("title_lines") or []) + " " + " ".join(
        line.get("text", "") for line in copy.get("cover_lines") or [] if isinstance(line, dict)
    )

    body = " ".join(copy.get("body_lines") or [])
    own = [item for item in images if item.get("selection_tier") == "own"]
    # A feature named in both the lead and another caption is a stronger tie than
    # a product name shared across an entire article. Index before the pool is capped.
    caption_tokens = {
        item.get("source_id"): set(re.findall(r"[a-z][a-z0-9_-]{3,}", str(item.get("caption") or "").lower()))
        for item in own
    }
    lead = next((key for key in preferred if key in caption_tokens), None)
    anchors = set(re.findall(r"[a-z][a-z0-9_-]{3,}", (headline + " " + body).lower()))
    anchors.update(caption_tokens.get(lead, set()))
    groups = [
        {key for key, tokens in caption_tokens.items() if token in tokens}
        for token in sorted(anchors)
    ]
    focused = min(
        (group for group in groups if 2 <= len(group) < len(own) and (not lead or lead in group)),
        key=len, default=set(),
    )

    def key(item):
        tier = item.get("selection_tier")
        source = item.get("source_id")
        rank = preferred.get(source, len(preferred)) if tier == "own" else len(preferred)
        return (
            tier == "library", tier == "story", source not in focused,
            rank, -_poster_match(item, headline), -_poster_match(item, body),
        )

    ranked = sorted(images, key=key)
    count = sum(item.get("source_id") in preferred for item in own)
    if focused:
        count = min(len(focused), max(2, count))
    if not count:
        count = sum(item.get("selection_tier") != "library" for item in ranked)
        count = min(count, max(2, len(copy.get("body_lines") or [])))
    return ranked[:min(max_count, max(1, min_count, count))]


def _poster_topic_terms(copy: dict[str, Any], own: list[dict[str, Any]]) -> list[str]:
    """Require a link to the story, not just its outlet, research firm or illustration style."""
    titles = " ".join(copy.get("title_lines") or [])
    captions = " ".join(str(row.get("caption") or "") for row in own).lower()
    terms = list(dict.fromkeys(re.findall(r"(?=([\u4e00-\u9fff]{2}))", titles.lower())))
    names = re.findall(r"[a-z][a-z0-9-]{2,}", titles.lower())
    generic = {"今年", "首个", "市场", "预计", "领先", "反超", "推出", "发布", "全球", "份额", "营收",
               "产品", "带来", "可以", "使用", "最新", "最高", "第一", "升级", "数据", "达到", "公司"}
    return [word for word in dict.fromkeys(names + terms) if word and word in captions and word not in generic][:4]


def _poster_library_matches(session, article, terms, industry_id, config, limit):
    """Try a bounded caption search for the missing shots before the general library search."""
    from sqlalchemy import or_

    if not terms or limit <= 0:
        return []
    ev = ImageRelevanceEvaluation
    industry = industry_id or getattr(article, "industry_id", None) or resolve_list_industry_id(None)
    candidates = image_assets_query(
        session, industry_id=industry, exclude_article_id=article.id,
        min_score=library_min_relevance_score(config), admit_by_verdict=library_admit_by_verdict(config),
    ).filter(
        ev.relevance_grade.in_(("A", "B")),
        or_(*(ev.caption.ilike(f"%{term}%") for term in terms)),
    )
    recent, hard = _recent_library_ids(session, config)
    rows = _library_rows_fresh_first(candidates, recent=recent, hard_exclude=hard, limit=32)
    rows.sort(key=lambda row: -sum(term in (row[0].caption or "").lower() for term in terms))
    matched = []
    for evaluation, title in rows:
        entry = _evaluation_entry(session, evaluation, source="library", selection_tier="library")
        if entry and is_renderable_local_image(entry.get("local_path")):
            entry.update(library_article_title=title, library_search_mode="poster_topic")
            matched.append(entry)
            if len(matched) >= max(6, 2 * limit):
                break
    return matched


def select_video_flash_images(
    session: Session,
    article: IngestedArticle,
    *,
    max_count: int = 5,
    min_count: int = 3,
    include_story_images: bool = True,
    industry_id: str | None = None,
    min_own_story_images: int | None = None,
    slot_queries: list[str] | None = None,
    poster_copy: dict[str, Any] | None = None,
) -> VideoImageSelectionResult:
    """Pick up to max_count images using A then B across own → story → library tiers."""
    max_n = max(1, int(max_count))
    min_n = min(max(1, int(min_count)), max_n)
    sel_cfg = _video_selection_cfg()
    if min_own_story_images is None:
        min_own_story_images = int(sel_cfg.get("min_own_story_images", 2))
    include_asset_library = bool(sel_cfg.get("include_asset_library", True))
    try:
        max_per_source_article = int(sel_cfg.get("library_max_per_source_article", 2))
    except (TypeError, ValueError):
        max_per_source_article = 2
    max_per_source_article = max(0, max_per_source_article)
    min_own_story = min(max(0, int(min_own_story_images)), max_n)
    library_source_counts: dict[str, int] = {}
    stats: dict[str, Any] = {}
    library_trace: dict[str, Any] = {
        "admit_by_verdict": library_admit_by_verdict(sel_cfg),
    }
    stats["min_own_story_images"] = min_own_story
    stats["include_asset_library"] = include_asset_library
    picked: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    queries = [str(q or "").strip() for q in (slot_queries or []) if str(q or "").strip()]
    if poster_copy and not queries and poster_copy.get("shot_ids"):
        # Skip cross-article and vector lookups when the article already has its
        # own usable evidence. A missing file or a duplicate must not count.
        own = _own_grade_pool(session, article.id, "A") + _own_grade_pool(session, article.id, "B")
        own = [item for item in own if is_renderable_local_image(item.get("local_path"))]
        if own:
            own = rank_poster_images(own, poster_copy, min_count=len(own), max_count=len(own))
            own = dedupe_image_entries(own, config=load_image_scoring_config())
        if own and own[0].get("source_id") in poster_copy["shot_ids"]:
            if len(own) >= max(min_n, min_own_story):
                picked = rank_poster_images(own, poster_copy, min_count=min_n, max_count=max_n)
                stats.update(picked_total=len(picked), picked_own_story=len(picked), poster_own_only=True)
                return VideoImageSelectionResult(ok=True, images=picked, stats=stats)
            if include_asset_library and len(own) < min_n:
                terms = _poster_topic_terms(poster_copy, own)
                candidates = _poster_library_matches(
                    session, article, terms, industry_id, sel_cfg, min_n - len(own),
                )
                if candidates:
                    supplemental = list(own)
                    _take_from_pool(
                        candidates, picked=supplemental,
                        seen_urls={normalize_image_url(str(x.get("url") or "")) for x in own},
                        max_count=max_n, stats=stats, stat_key="picked_poster_library",
                        library_source_counts={}, max_per_source_article=max_per_source_article,
                    )
                    supplemental = dedupe_image_entries(supplemental, config=load_image_scoring_config())
                    if len(supplemental) >= min_n:
                        picked = rank_poster_images(supplemental, poster_copy, min_count=min_n, max_count=max_n)
                        stats.update(picked_total=len(picked), picked_own_story=len(own), poster_topic_match=True)
                        return VideoImageSelectionResult(ok=True, images=picked, stats=stats)
    if queries and include_asset_library:
        stats["slot_queries"] = queries[:max_n]
        for query in queries[:max_n]:
            if len(picked) >= max_n:
                break
            hit = None
            for grade in ("A", "B"):
                hit = _first_library_for_query(
                    session,
                    article,
                    query,
                    grade,  # type: ignore[arg-type]
                    seen_urls=seen_urls,
                    industry_id=industry_id,
                )
                if hit:
                    break
            if not hit:
                continue
            url = normalize_image_url(str(hit.get("url") or hit.get("original_url") or ""))
            if url:
                seen_urls.add(url)
            picked.append(dict(hit, auto_selected=True))
            stats["picked_slot_query"] = int(stats.get("picked_slot_query") or 0) + 1

    pools_by_grade: dict[str, tuple[list, list, list]] = {}
    for grade in ("A", "B"):
        own_pool, story_pool, library_pool = _grade_pools_for_article(
            session,
            article,
            grade,
            include_story_images=include_story_images,
            include_asset_library=include_asset_library,
            industry_id=industry_id,
            library_trace=library_trace,
        )
        if poster_copy:
            own_pool = rank_poster_images(own_pool, poster_copy, min_count=len(own_pool), max_count=len(own_pool))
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
                library_source_counts=library_source_counts,
                max_per_source_article=max_per_source_article,
            )

    for grade in ("A", "B"):
        _fill_from_pools(use_library=False, grade=grade)
        if _own_story_picked_count(picked) >= min_own_story or len(picked) >= max_n:
            break

    if include_asset_library:
        for grade in ("A", "B"):
            _fill_from_pools(use_library=True, grade=grade)

    picked = dedupe_image_entries(picked, config=load_image_scoring_config())[:max_n]
    ab_only = [
        img
        for img in picked
        if _grade_letter(img.get("relevance_grade") or img.get("selection_grade")) in ALLOWED_GRADES
    ]

    if library_trace:
        stats["library_trace"] = library_trace
    stats["picked_total"] = len(ab_only)
    stats["picked_own_story"] = _own_story_picked_count(ab_only)
    stats["target_count"] = max_n
    stats["min_count"] = min_n

    if not ab_only:
        search_scope = (
            "本文章配图 → 同题库（同题聚类/标题相近）→ 配图素材库"
            if include_asset_library
            else "本文章配图 → 同题库（同题聚类/标题相近）"
        )
        skip_diag = _ab_skip_diagnostics(session, article.id)
        stats["own_ab_skip"] = skip_diag
        reason = (
            "无法制作视频：未找到任何 B 级及以上（A/B）可渲染配图。"
            f"已按顺序检索：{search_scope}；"
            "C/D 级配图不会用于成片。"
        )
        own_ab = int(skip_diag.get("ab_graded_own") or 0)
        if own_ab > 0:
            path_n = int(skip_diag.get("skipped_no_renderable_path") or 0)
            if path_n > 0:
                reason += (
                    f" 本文章有 {own_ab} 张 A/B 级评分配图，"
                    f"{path_n} 张本地文件缺失或无法解码。"
                    "可重新下载/评分配图，或在素材库替换。"
                )
        return VideoImageSelectionResult(ok=False, images=[], reason=reason, stats=stats)

    if len(ab_only) < min_n:
        scope_note = (
            "已检索本文章、同题库与配图素材库"
            if include_asset_library
            else "已检索本文章与同题库（未启用素材库配图）"
        )
        reason = (
            f"无法制作视频：仅找到 {len(ab_only)} 张 B 级及以上配图，少于成片所需 {min_n} 张。"
            f"（最多 {max_n} 张；{scope_note}，未使用 C/D 级。）"
        )
        skip_diag = _ab_skip_diagnostics(session, article.id)
        stats["own_ab_skip"] = skip_diag
        own_ab = int(skip_diag.get("ab_graded_own") or 0)
        path_n = int(skip_diag.get("skipped_no_renderable_path") or 0)
        if path_n > 0 and own_ab > len(ab_only):
            reason += (
                f" 本文章部分 A/B 配图本地文件缺失或无法解码（{path_n} 张）。"
            )
        trace = stats.get("library_trace") if isinstance(stats.get("library_trace"), dict) else {}
        if include_asset_library and trace:
            knn_a = int(trace.get("a_vector_knn") or 0)
            knn_b = int(trace.get("b_vector_knn") or 0)
            pooled_a = int(trace.get("a_vector_pooled") or 0)
            pooled_b = int(trace.get("b_vector_pooled") or 0)
            if (knn_a or knn_b) and pooled_a + pooled_b == 0:
                reason += (
                    " 配图素材库向量召回后余弦相似度过滤为 0，"
                    "已尝试关键词回退（若仍不足请调低 image_search.search.min_cosine 或补向量）。"
                )
        return VideoImageSelectionResult(ok=False, images=ab_only, reason=reason, stats=stats)

    for img in ab_only:
        path = img.get("local_path")
        if path and not str(path).startswith("/"):
            img["local_path"] = to_data_url_path(path)

    return VideoImageSelectionResult(ok=True, images=ab_only, reason=None, stats=stats)
