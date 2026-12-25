"""Story clustering: title similarity + keywords + entities + content + time window."""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Iterable, List, Optional, Set

from sqlalchemy import func
from sqlalchemy.orm import Session
from loguru import logger

_story_write_lock = threading.RLock()

from services.ingestion.story_primary import refresh_story_primary
from src.db.models.ingestion import (
    ArticleImage,
    IngestedArticle,
    Story,
    StoryArticle,
    StoryAsset,
    StoryClusterCorrection,
    StoryClusterDecision,
    StoryClusterFeedback,
)
from src.utils.shadow_reads import shadow_read_scope

TITLE_NOISE = re.compile(
    r"(独家|刚刚|重磅|突发|首发|深度|原创|快讯|丨|｜|\||!|！|\?|？|…)"
)
DEFAULT_THRESHOLD = 0.72
DEFAULT_HOURS_WINDOW = 72
CONTENT_SNIPPET_LEN = 500
MAX_CLUSTER_CANDIDATES = 200
MAX_EXACT_TITLE_CANDIDATES = 50
_ENTITY_NAMES: list[str] | None = None


def normalize_title(title: str) -> str:
    text = (title or "").strip().lower()
    text = TITLE_NOISE.sub("", text)
    text = re.sub(r"\s+", "", text)
    return text


def title_similarity(left: str, right: str) -> float:
    a = normalize_title(left)
    b = normalize_title(right)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def keywords_jaccard(left: Iterable[str], right: Iterable[str]) -> float:
    a = {k.strip().lower() for k in left if k and str(k).strip()}
    b = {k.strip().lower() for k in right if k and str(k).strip()}
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def load_keywords(article: IngestedArticle) -> List[str]:
    try:
        data = json.loads(article.keywords_json or "[]")
        return [str(x) for x in data] if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def load_entity_names() -> list[str]:
    global _ENTITY_NAMES
    if _ENTITY_NAMES is None:
        from services.ingestion.article_scorer import load_scoring_config

        cfg = load_scoring_config()
        names = (cfg.get("tier1_companies") or []) + (cfg.get("tier2_companies") or [])
        _ENTITY_NAMES = [str(name) for name in names if name]
    return _ENTITY_NAMES


def extract_entities(article: IngestedArticle) -> set[str]:
    text = " ".join(
        [
            article.title or "",
            article.summary or "",
            " ".join(load_keywords(article)),
        ]
    ).lower()
    found: set[str] = set()
    for name in load_entity_names():
        token = name.lower()
        if token in text:
            found.add(token)
    return found


def entities_jaccard(left: IngestedArticle, right: IngestedArticle) -> float:
    a = extract_entities(left)
    b = extract_entities(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def normalize_content_snippet(text: str) -> str:
    cleaned = re.sub(r"\s+", "", (text or "").strip().lower())
    return cleaned[:CONTENT_SNIPPET_LEN]


def content_snippet_similarity(left: IngestedArticle, right: IngestedArticle) -> float:
    left_text = normalize_content_snippet(
        left.content_text or left.summary or left.title or ""
    )
    right_text = normalize_content_snippet(
        right.content_text or right.summary or right.title or ""
    )
    if not left_text or not right_text:
        return 0.0
    return SequenceMatcher(None, left_text, right_text).ratio()


@dataclass
class ClusterMatch:
    story_id: str
    score: float
    article_id: str
    cluster_method: str = "rule"


def score_pair(article: IngestedArticle, other: IngestedArticle) -> float:
    t_score = title_similarity(article.title, other.title)
    k_score = keywords_jaccard(load_keywords(article), load_keywords(other))
    e_score = entities_jaccard(article, other)
    c_score = content_snippet_similarity(article, other)
    theme_bonus = 0.08 if article.theme and article.theme == other.theme else 0.0
    return t_score * 0.45 + k_score * 0.2 + e_score * 0.2 + c_score * 0.15 + theme_bonus


def _ensure_orphan_story(
    session: Session,
    orphan: IngestedArticle,
    *,
    score: float,
) -> str:
    with _story_write_lock:
        return _ensure_orphan_story_locked(session, orphan, score=score)


def _ensure_orphan_story_locked(
    session: Session,
    orphan: IngestedArticle,
    *,
    score: float,
) -> str:
    if orphan.story_id:
        return orphan.story_id
    story = Story(
        canonical_title=orphan.title,
        topic_keywords_json=json.dumps(load_keywords(orphan), ensure_ascii=False),
        cluster_method="rule",
        cluster_score=score,
        article_count=1,
        primary_article_id=orphan.id,
    )
    session.add(story)
    session.flush()
    orphan.story_id = story.id
    session.add(
        StoryArticle(
            story_id=story.id,
            article_id=orphan.id,
            role="primary",
            similarity_score=score,
        )
    )
    session.flush()
    expand_story_assets(session, story.id)
    return story.id


def find_best_story_match(
    session: Session,
    article: IngestedArticle,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    hours_window: int | None = None,
    config: dict | None = None,
    on_progress=None,
    _shadow_out: list[dict] | None = None,
) -> Optional[ClusterMatch]:
    from services.ingestion.story_cluster_config import load_story_cluster_config
    from services.ingestion.story_cluster_scoring import evaluate_pair_match

    cfg = config or load_story_cluster_config()
    if hours_window is None:
        hours_window = int(cfg.get("hours_window", DEFAULT_HOURS_WINDOW))
    else:
        hours_window = int(hours_window)
    event_match_cfg = cfg.get("event_match") or {}
    event_mode = str(event_match_cfg.get("mode", "off")).strip().lower()
    if event_mode not in {"off", "shadow", "enforce"}:
        event_mode = "off"
    if threshold != DEFAULT_THRESHOLD:
        cfg = {**cfg, "title_threshold": threshold}
    if hours_window != int(cfg.get("hours_window", DEFAULT_HOURS_WINDOW)):
        cfg = {**cfg, "hours_window": hours_window}

    if article.story_id:
        return ClusterMatch(story_id=article.story_id, score=1.0, article_id=article.id)

    window_start = None
    window_end = None
    if article.published_at:
        window_start = article.published_at - timedelta(hours=hours_window)
        window_end = article.published_at + timedelta(hours=hours_window)
    else:
        window_end = datetime.utcnow() + timedelta(hours=1)
        window_start = datetime.utcnow() - timedelta(hours=hours_window)

    q = session.query(IngestedArticle).filter(IngestedArticle.id != article.id)
    story_cfg = cfg.get("story_match") or {}
    if story_cfg.get("industry_scope", True) and article.industry_id:
        q = q.filter(IngestedArticle.industry_id == article.industry_id)
    if article.published_at:
        q = q.filter(
            IngestedArticle.published_at.isnot(None),
            IngestedArticle.published_at >= window_start,
            IngestedArticle.published_at <= window_end,
        )
    else:
        q = q.filter(
            IngestedArticle.created_at >= window_start,
            IngestedArticle.created_at <= window_end,
        )
    candidates = (
        q.order_by(IngestedArticle.published_at.desc().nullslast())
        .limit(MAX_CLUSTER_CANDIDATES)
        .all()
    )
    if (
        event_mode == "enforce"
        and len(candidates) >= MAX_CLUSTER_CANDIDATES
        and article.title
    ):
        # A dense breaking-news window can push same-headline reports just past
        # the recency cap. Fetch a small exact-title supplement without
        # changing the normal candidate query or scoring path.
        exact_title_candidates = (
            q.filter(func.lower(IngestedArticle.title) == article.title.lower())
            .order_by(IngestedArticle.published_at.desc().nullslast())
            .limit(MAX_EXACT_TITLE_CANDIDATES)
            .all()
        )
        known_ids = {candidate.id for candidate in candidates}
        candidates.extend(
            candidate
            for candidate in exact_title_candidates
            if candidate.id not in known_ids
        )
    if on_progress is not None:
        on_progress(f"归类候选 {len(candidates)} 篇")

    best_story: Optional[ClusterMatch] = None
    best_orphan: Optional[ClusterMatch] = None
    story_matches: dict[str, ClusterMatch] = {}
    story_anchors: dict[str, IngestedArticle | None] = {}
    story_anchor_checked: set[str] = set()
    shadow_candidates: list[dict] = []
    manual_separations: dict[str, list[IngestedArticle]] = {}
    candidate_story_ids = {other.story_id for other in candidates if other.story_id}
    if candidate_story_ids:
        feedback_rows = (
            session.query(StoryClusterFeedback)
            .filter(
                StoryClusterFeedback.active.is_(True),
                StoryClusterFeedback.story_id.in_(candidate_story_ids),
            )
            .all()
        )
        for feedback in feedback_rows:
            separated = session.get(IngestedArticle, feedback.separated_article_id)
            if separated is not None:
                manual_separations.setdefault(feedback.story_id, []).append(separated)

    manual_separation_cache: dict[str, bool] = {}

    def _blocked_by_manual_separation(story_id: str) -> bool:
        if story_id in manual_separation_cache:
            return manual_separation_cache[story_id]
        separated_articles = manual_separations.get(story_id, [])
        if not separated_articles:
            manual_separation_cache[story_id] = False
            return False
        from services.ingestion.story_cluster_event import classify_event_pair

        for separated in separated_articles:
            try:
                decision = classify_event_pair(article, separated, config=cfg)
            except Exception as exc:
                logger.warning(
                    "story manual-separation comparison failed error_type={}",
                    type(exc).__name__,
                )
                manual_separation_cache[story_id] = True
                return True
            if decision.recommended_action == "auto_match":
                manual_separation_cache[story_id] = True
                return True
        manual_separation_cache[story_id] = False
        return False

    def _consider_story_match(match: ClusterMatch) -> None:
        existing = story_matches.get(match.story_id)
        if existing is None or match.score > existing.score:
            story_matches[match.story_id] = match

    def _resolve_story_primary(story_id: str) -> IngestedArticle | None:
        if story_id in story_anchor_checked:
            return story_anchors.get(story_id)
        story_anchor_checked.add(story_id)
        story = session.get(Story, story_id)
        if story is None or not story.primary_article_id:
            story_anchors[story_id] = None
            return None
        anchor = session.get(IngestedArticle, story.primary_article_id)
        if anchor is None:
            story_anchors[story_id] = None
            return None
        membership = (
            session.query(StoryArticle.id)
            .filter_by(story_id=story_id, article_id=anchor.id)
            .first()
        )
        story_anchors[story_id] = anchor if membership is not None else None
        return story_anchors[story_id]

    if story_cfg.get("enabled", True):
        from services.ingestion.story_cluster_story_match import (
            collect_story_ids_from_articles,
            evaluate_article_vs_story,
            load_story_data,
        )

        story_ids = collect_story_ids_from_articles(candidates)
        stories, members_by_story = load_story_data(
            session,
            story_ids,
            max_members=int(story_cfg.get("max_members", 5)),
        )
        for story_id in story_ids:
            if _blocked_by_manual_separation(story_id):
                continue
            story = stories.get(story_id)
            if story is None:
                continue
            members = members_by_story.get(story_id, [])
            if not members:
                continue
            anchor = next(
                (member for member in members if member.id == story.primary_article_id),
                None,
            )
            if event_mode == "enforce" and anchor is None:
                story_anchors[story_id] = None
                story_anchor_checked.add(story_id)
                continue
            if anchor is None:
                anchor = members[0]
            story_anchors[story_id] = anchor
            story_anchor_checked.add(story_id)
            result = evaluate_article_vs_story(article, story, members, config=cfg)
            if event_mode == "enforce":
                from services.ingestion.story_cluster_event import classify_event_pair

                try:
                    anchor_decision = classify_event_pair(article, anchor, config=cfg)
                except Exception as exc:
                    logger.warning(
                        "story anchor event comparison failed mode=enforce error_type={}",
                        type(exc).__name__,
                    )
                    continue
                if anchor_decision.recommended_action != "auto_match":
                    continue
            if not result.should_match:
                continue
            _consider_story_match(
                ClusterMatch(
                    story_id=story_id,
                    score=result.final_score,
                    article_id=anchor.id,
                    cluster_method=result.cluster_method,
                )
            )

    for index, other in enumerate(candidates, start=1):
        if on_progress is not None and (index == 1 or index % 20 == 0):
            on_progress(f"归类比较 {index}/{len(candidates)}")
        if other.story_id and _blocked_by_manual_separation(other.story_id):
            continue
        result = evaluate_pair_match(article, other, config=cfg)
        event_decision = None
        if event_mode in {"shadow", "enforce"}:
            from services.ingestion.story_cluster_event import classify_event_pair

            try:
                event_decision = classify_event_pair(article, other, config=cfg)
            except Exception as exc:
                logger.warning(
                    "story event comparison failed mode={} error_type={}",
                    event_mode,
                    type(exc).__name__,
                )
                if event_mode == "enforce":
                    continue
                event_decision = None
            if event_mode == "shadow" and event_decision is not None:
                shadow_candidates.append(
                    {
                        "candidate": other,
                        "legacy": result,
                        "event": event_decision,
                    }
                )
            if event_mode == "enforce" and result.should_match:
                if event_decision is None:
                    continue
                if event_decision.recommended_action != "auto_match":
                    continue
                if other.story_id:
                    anchor = (
                        _resolve_story_primary(other.story_id)
                        if other.story_id not in story_anchor_checked
                        else story_anchors.get(other.story_id)
                    )
                    if anchor is None:
                        continue
                    if anchor.id != other.id:
                        try:
                            anchor_decision = classify_event_pair(article, anchor, config=cfg)
                        except Exception as exc:
                            logger.warning(
                                "story anchor event comparison failed mode=enforce error_type={}",
                                type(exc).__name__,
                            )
                            continue
                        if anchor_decision.recommended_action != "auto_match":
                            continue
        if not result.should_match:
            continue
        score = result.final_score
        if other.story_id:
            _consider_story_match(
                ClusterMatch(
                    story_id=other.story_id,
                    score=score,
                    article_id=other.id,
                    cluster_method=result.cluster_method,
                )
            )
        elif best_orphan is None or score > best_orphan.score:
            best_orphan = ClusterMatch(
                story_id="",
                score=score,
                article_id=other.id,
                cluster_method=result.cluster_method,
            )

    ambiguous_story_match = False
    if story_matches:
        ranked = sorted(story_matches.values(), key=lambda match: match.score, reverse=True)
        margin = float(story_cfg.get("match_margin", 0.0))
        if event_mode == "enforce":
            # Equal-scoring events across separate Stories are ambiguous. Keep
            # the new article independent for review instead of choosing by row
            # order when no calibrated margin has been configured.
            margin = max(margin, 1e-9)
        best_story = ranked[0]
        if margin > 0 and len(ranked) > 1 and ranked[0].score - ranked[1].score < margin:
            best_story = None
            ambiguous_story_match = event_mode == "enforce"

    selected_match = best_story
    if best_orphan is not None:
        other = session.get(IngestedArticle, best_orphan.article_id)
        if (
            selected_match is None
            and not ambiguous_story_match
            and other is not None
            and not other.story_id
        ):
            story_id = _ensure_orphan_story(session, other, score=best_orphan.score)
            selected_match = ClusterMatch(
                story_id=story_id,
                score=best_orphan.score,
                article_id=other.id,
                cluster_method=best_orphan.cluster_method,
            )
    if event_mode == "shadow" and shadow_candidates and _shadow_out is not None:
        _shadow_out.extend(shadow_candidates)
    return selected_match


def _record_event_shadow_decisions(
    session: Session,
    article: IngestedArticle,
    candidates: list[dict],
    config: dict,
) -> None:
    """Persist a bounded comparison sample without making ingest depend on it."""
    from loguru import logger

    # Keep every old positive plus the highest scoring negatives, with a firm
    # cap so a busy news window cannot create an unbounded shadow write burst.
    ordered = sorted(
        candidates,
        key=lambda item: (
            bool(item["legacy"].should_match),
            float(item["legacy"].blended_score),
        ),
        reverse=True,
    )
    selected: list[dict] = []
    seen: set[str] = set()
    for item in ordered:
        candidate_id = item["candidate"].id
        if candidate_id in seen:
            continue
        if len(selected) >= 10:
            break
        seen.add(candidate_id)
        selected.append(item)
    if not selected:
        return

    # Flush ordinary ingest writes first. The savepoint isolates a missing or
    # unavailable shadow table while preserving the caller's outer transaction.
    session.flush()
    rows = []
    for item in selected:
        legacy = item["legacy"]
        event = item["event"]
        rows.append(
            StoryClusterDecision(
                article_id=article.id,
                candidate_article_id=item["candidate"].id,
                mode="shadow",
                event_label=event.label,
                recommended_action=event.recommended_action,
                confidence=event.confidence,
                reason_codes_json=json.dumps(event.reason_codes, ensure_ascii=False),
                evidence_json=json.dumps(event.evidence, ensure_ascii=False, sort_keys=True),
                legacy_should_match=bool(legacy.should_match),
                legacy_score=float(legacy.blended_score),
                legacy_method=str(legacy.cluster_method),
                evaluator_version=event.version,
                config_version=str((config.get("event_match") or {}).get("version", "event-v1")),
            )
        )
    try:
        with session.begin_nested():
            session.add_all(rows)
            session.flush()
    except Exception as exc:
        logger.warning(
            "story event shadow persistence failed error_type={}",
            type(exc).__name__,
        )


def assign_article_to_story(
    session: Session,
    article: IngestedArticle,
    *,
    threshold: float = DEFAULT_THRESHOLD,
    hours_window: int | None = None,
    config: dict | None = None,
    on_progress=None,
) -> Optional[str]:
    if article.story_id:
        return article.story_id

    from services.ingestion.story_cluster_config import load_story_cluster_config

    effective_config = config or load_story_cluster_config()
    shadow_candidates: list[dict] = []
    match = find_best_story_match(
        session,
        article,
        threshold=threshold,
        hours_window=hours_window,
        config=effective_config,
        on_progress=on_progress,
        _shadow_out=shadow_candidates,
    )
    with _story_write_lock:
        story_id = _assign_story_write(session, article, match)
    event_mode = str((effective_config.get("event_match") or {}).get("mode", "off")).lower()
    if event_mode == "shadow" and shadow_candidates:
        _record_event_shadow_decisions(session, article, shadow_candidates, effective_config)
    return story_id


def _assign_story_write(session: Session, article: IngestedArticle, match) -> Optional[str]:
    if match:
        story = session.get(Story, match.story_id)
        if story is None:
            return None
        article.story_id = story.id
        role = "related"
        existing_primary = (
            session.query(StoryArticle)
            .filter_by(story_id=story.id, role="primary")
            .first()
        )
        if existing_primary is None:
            role = "primary"
        link = StoryArticle(
            story_id=story.id,
            article_id=article.id,
            role=role,
            similarity_score=match.score,
        )
        session.add(link)
        session.flush()
        story.article_count = (story.article_count or 0) + 1
        story.cluster_method = match.cluster_method
        story.cluster_score = match.score
        story.updated_at = datetime.utcnow()
        expand_story_assets(session, story.id)
        refresh_story_primary(session, story.id)
        return story.id

    story = Story(
        canonical_title=article.title,
        topic_keywords_json=json.dumps(load_keywords(article), ensure_ascii=False),
        cluster_method="rule",
        cluster_score=1.0,
        article_count=1,
    )
    session.add(story)
    session.flush()
    article.story_id = story.id
    story.primary_article_id = article.id
    session.add(
        StoryArticle(
            story_id=story.id,
            article_id=article.id,
            role="primary",
            similarity_score=1.0,
        )
    )
    session.flush()
    expand_story_assets(session, story.id)
    return story.id


def expand_story_assets(session: Session, story_id: str) -> int:
    """Merge images from all member articles into story_assets (dedupe by URL)."""
    session.query(StoryAsset).filter_by(story_id=story_id, asset_type="image").delete()
    member_ids = [
        row.article_id
        for row in session.query(StoryArticle).filter_by(story_id=story_id).all()
    ]
    if not member_ids:
        return 0

    def load_batched_images() -> dict[str, list[tuple]]:
        rows = []
        for start in range(0, len(member_ids), 500):
            chunk = member_ids[start : start + 500]
            rows.extend(
                session.query(
                    ArticleImage.article_id,
                    ArticleImage.original_url,
                    ArticleImage.local_path,
                    ArticleImage.download_status,
                    ArticleImage.sort_order,
                )
                .filter(ArticleImage.article_id.in_(chunk))
                .order_by(ArticleImage.article_id, ArticleImage.sort_order)
                .all()
            )
        result: dict[str, list[tuple]] = {article_id: [] for article_id in member_ids}
        for row in rows:
            result[row.article_id].append(tuple(row))
        return result

    def load_legacy_images() -> dict[str, list[tuple]]:
        result: dict[str, list[tuple]] = {}
        for article_id in member_ids:
            rows = (
                session.query(
                    ArticleImage.article_id,
                    ArticleImage.original_url,
                    ArticleImage.local_path,
                    ArticleImage.download_status,
                    ArticleImage.sort_order,
                )
                .filter_by(article_id=article_id)
                .order_by(ArticleImage.sort_order)
                .all()
            )
            result.setdefault(article_id, []).extend(tuple(row) for row in rows)
        return result

    mode = os.getenv("AINEWS_STORY_ASSET_BATCH_READS", "on").strip().lower()
    if mode not in {"off", "shadow", "on"}:
        mode = "on"
    if mode == "off":
        images_by_article = load_legacy_images()
    elif mode == "shadow":
        images_by_article = load_legacy_images()
        try:
            with shadow_read_scope(session) as can_compare:
                if can_compare:
                    batched_images = load_batched_images()
                    if batched_images != images_by_article:
                        logger.warning("story asset batch shadow mismatch story_id={}", story_id)
        except Exception as exc:
            logger.warning(
                "story asset batch shadow candidate failed story_id={} error_type={}",
                story_id,
                type(exc).__name__,
            )
    else:
        images_by_article = load_batched_images()

    seen_urls: Set[str] = set()
    added = 0
    sort_order = 0
    for article_id in member_ids:
        for _image_article_id, original_url, local_path, download_status, _sort_order in images_by_article[article_id]:
            key = original_url.strip()
            if not key or key in seen_urls:
                continue
            seen_urls.add(key)
            sort_order += 1
            payload = {
                "original_url": original_url,
                "local_path": local_path,
                "download_status": download_status,
            }
            session.add(
                StoryAsset(
                    story_id=story_id,
                    asset_type="image",
                    source_article_id=article_id,
                    payload_json=json.dumps(payload, ensure_ascii=False),
                    is_selected=True,
                    sort_order=sort_order,
                )
            )
            added += 1

    story = session.get(Story, story_id)
    if story:
        story.updated_at = datetime.utcnow()
    return added


def _capture_cluster_state(
    session: Session,
    article_ids: Iterable[str],
    story_ids: Iterable[str] = (),
) -> dict:
    affected_story_ids = {story_id for story_id in story_ids if story_id}
    selected_article_ids = {article_id for article_id in article_ids if article_id}
    for article_id in selected_article_ids:
        article = session.get(IngestedArticle, article_id)
        if article and article.story_id:
            affected_story_ids.add(article.story_id)

    stories = []
    links = []
    assets = []
    feedback = []
    if affected_story_ids:
        stories = [
            {
                "id": row.id,
                "canonical_title": row.canonical_title,
                "topic_keywords_json": row.topic_keywords_json,
                "cluster_method": row.cluster_method,
                "cluster_score": row.cluster_score,
                "article_count": row.article_count,
                "primary_article_id": row.primary_article_id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            }
            for row in session.query(Story).filter(Story.id.in_(affected_story_ids)).all()
        ]
        links = [
            {
                "id": row.id,
                "story_id": row.story_id,
                "article_id": row.article_id,
                "role": row.role,
                "similarity_score": row.similarity_score,
            }
            for row in session.query(StoryArticle)
            .filter(StoryArticle.story_id.in_(affected_story_ids))
            .all()
        ]
        selected_article_ids.update(row[0] for row in session.query(StoryArticle.article_id)
                                    .filter(StoryArticle.story_id.in_(affected_story_ids)).all())
        assets = [
            {
                "id": row.id,
                "story_id": row.story_id,
                "asset_type": row.asset_type,
                "source_article_id": row.source_article_id,
                "payload_json": row.payload_json,
                "is_selected": row.is_selected,
                "sort_order": row.sort_order,
            }
            for row in session.query(StoryAsset)
            .filter(StoryAsset.story_id.in_(affected_story_ids))
            .all()
        ]
    feedback_query = session.query(StoryClusterFeedback)
    if affected_story_ids and selected_article_ids:
        feedback_query = feedback_query.filter(
            (StoryClusterFeedback.story_id.in_(affected_story_ids))
            | (StoryClusterFeedback.separated_article_id.in_(selected_article_ids))
        )
    elif affected_story_ids:
        feedback_query = feedback_query.filter(
            StoryClusterFeedback.story_id.in_(affected_story_ids)
        )
    elif selected_article_ids:
        feedback_query = feedback_query.filter(
            StoryClusterFeedback.separated_article_id.in_(selected_article_ids)
        )
    else:
        feedback_query = None
    if feedback_query is not None:
        feedback = [
            {
                "id": row.id,
                "correction_id": row.correction_id,
                "separated_article_id": row.separated_article_id,
                "story_id": row.story_id,
                "active": row.active,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in feedback_query.all()
        ]
    articles = {
        row.id: row.story_id
        for row in session.query(IngestedArticle)
        .filter(IngestedArticle.id.in_(selected_article_ids))
        .all()
    } if selected_article_ids else {}
    return {
        "stories": stories,
        "articles": articles,
        "links": links,
        "assets": assets,
        "feedback": feedback,
    }


def _begin_cluster_correction(
    session: Session,
    *,
    action: str,
    article_ids: Iterable[str],
    before_state: dict,
) -> StoryClusterCorrection:
    row = StoryClusterCorrection(
        action=action,
        active=True,
        article_ids_json=json.dumps(list(article_ids), ensure_ascii=False),
        before_state_json=json.dumps(before_state, ensure_ascii=False),
    )
    session.add(row)
    session.flush()
    return row


def _finish_cluster_correction(
    session: Session,
    correction: StoryClusterCorrection,
    story_ids: Iterable[str],
) -> None:
    session.flush()
    affected_story_ids = sorted({story_id for story_id in story_ids if story_id})
    member_map = {}
    story_snapshots = {}
    for story_id in affected_story_ids:
        story = session.get(Story, story_id)
        if story is not None:
            story_snapshots[story_id] = {
                "canonical_title": story.canonical_title,
                "topic_keywords_json": story.topic_keywords_json,
                "cluster_method": story.cluster_method,
                "cluster_score": story.cluster_score,
                "article_count": story.article_count,
                "primary_article_id": story.primary_article_id,
                "created_at": story.created_at.isoformat() if story.created_at else None,
                "updated_at": story.updated_at.isoformat() if story.updated_at else None,
            }
        member_map[story_id] = sorted(
            row[0]
            for row in session.query(StoryArticle.article_id)
            .filter_by(story_id=story_id)
            .all()
        )
    member_map["__story_snapshots__"] = story_snapshots
    member_map["__asset_snapshots__"] = {
        row.id: {
            "story_id": row.story_id,
            "asset_type": row.asset_type,
            "source_article_id": row.source_article_id,
            "payload_json": row.payload_json,
            "is_selected": row.is_selected,
            "sort_order": row.sort_order,
        }
        for row in session.query(StoryAsset)
        .filter(StoryAsset.story_id.in_(affected_story_ids))
        .order_by(StoryAsset.id)
        .all()
    } if affected_story_ids else {}
    article_ids = set(json.loads(correction.before_state_json).get("articles", {}))
    after_article_story = {
        article_id: article.story_id
        for article_id in article_ids
        if (article := session.get(IngestedArticle, article_id)) is not None
    }
    feedback_scope = _correction_feedback_scope(
        session,
        affected_story_ids=affected_story_ids,
        article_ids=article_ids,
    )
    member_map["__feedback_rows__"] = [
        _feedback_snapshot_payload(row) for row in feedback_scope
    ]
    correction.affected_story_ids_json = json.dumps(affected_story_ids)
    correction.after_members_json = json.dumps(member_map)
    correction.after_article_story_json = json.dumps(after_article_story)
    session.flush()


def _feedback_snapshot_payload(row: StoryClusterFeedback) -> dict:
    return {
        "id": row.id,
        "correction_id": row.correction_id,
        "separated_article_id": row.separated_article_id,
        "story_id": row.story_id,
        "active": row.active,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _correction_feedback_scope(
    session: Session,
    *,
    affected_story_ids: Iterable[str],
    article_ids: Iterable[str],
) -> list[StoryClusterFeedback]:
    story_ids = {value for value in affected_story_ids if value}
    selected_article_ids = {value for value in article_ids if value}
    query = session.query(StoryClusterFeedback)
    if story_ids and selected_article_ids:
        query = query.filter(
            StoryClusterFeedback.story_id.in_(story_ids)
            | StoryClusterFeedback.separated_article_id.in_(selected_article_ids)
        )
    elif story_ids:
        query = query.filter(StoryClusterFeedback.story_id.in_(story_ids))
    elif selected_article_ids:
        query = query.filter(
            StoryClusterFeedback.separated_article_id.in_(selected_article_ids)
        )
    else:
        return []
    return query.order_by(StoryClusterFeedback.id).all()


def _rebuild_story_after_correction(session: Session, story_id: str) -> None:
    session.flush()
    story = session.get(Story, story_id)
    if story is None:
        return
    links = session.query(StoryArticle).filter_by(story_id=story_id).all()
    if not links:
        session.query(StoryAsset).filter_by(story_id=story_id).delete(synchronize_session=False)
        session.delete(story)
        session.flush()
        return
    story.article_count = len(links)
    story.cluster_method = "manual"
    story.cluster_score = 1.0
    story.updated_at = datetime.utcnow()
    session.flush()
    primary_id = refresh_story_primary(session, story_id)
    primary = session.get(IngestedArticle, primary_id) if primary_id else None
    if primary is not None:
        story.canonical_title = primary.title or ""
        story.topic_keywords_json = json.dumps(load_keywords(primary), ensure_ascii=False)
    expand_story_assets(session, story_id)


def split_article_from_story(
    session: Session,
    story_id: str,
    article_id: str,
    *,
    expected_article_ids: Iterable[str],
) -> tuple[str, str]:
    story = session.get(Story, story_id)
    article = session.get(IngestedArticle, article_id)
    if story is None or article is None:
        raise ValueError("Story or article not found")
    actual_article_ids = {
        row[0]
        for row in session.query(StoryArticle.article_id).filter_by(story_id=story_id).all()
    }
    if actual_article_ids != {str(value) for value in expected_article_ids}:
        raise ValueError("Story membership changed. Refresh and retry.")
    if article.story_id != story_id or article_id not in actual_article_ids:
        raise ValueError("Article is not a member of this Story")

    before_state = _capture_cluster_state(session, [article_id], [story_id])
    correction = _begin_cluster_correction(
        session,
        action="split",
        article_ids=[article_id],
        before_state=before_state,
    )
    session.query(StoryArticle).filter_by(story_id=story_id, article_id=article_id).delete(
        synchronize_session=False
    )
    article.story_id = None
    session.flush()

    new_story = Story(
        canonical_title=article.title or "",
        topic_keywords_json=json.dumps(load_keywords(article), ensure_ascii=False),
        cluster_method="manual",
        cluster_score=1.0,
        article_count=1,
        primary_article_id=article.id,
    )
    session.add(new_story)
    session.flush()
    article.story_id = new_story.id
    session.add(
        StoryArticle(
            story_id=new_story.id,
            article_id=article.id,
            role="primary",
            similarity_score=1.0,
        )
    )
    session.flush()
    _rebuild_story_after_correction(session, story_id)
    _rebuild_story_after_correction(session, new_story.id)

    remaining_article_ids = [
        row[0]
        for row in session.query(StoryArticle.article_id).filter_by(story_id=story_id).all()
    ]
    if remaining_article_ids:
        session.add(
            StoryClusterFeedback(
                correction_id=correction.id,
                separated_article_id=article_id,
                story_id=story_id,
                active=True,
            )
        )
    _finish_cluster_correction(session, correction, [story_id, new_story.id])
    return new_story.id, correction.id


def undo_story_correction(session: Session, correction_id: str) -> dict:
    correction = session.get(StoryClusterCorrection, correction_id)
    if correction is None:
        raise ValueError("Correction not found")
    if not correction.active:
        raise ValueError("Correction has already been undone")

    affected_story_ids = json.loads(correction.affected_story_ids_json or "[]")
    expected_members = json.loads(correction.after_members_json or "{}")
    expected_feedback = expected_members.pop("__feedback_rows__", None)
    expected_story_snapshots = expected_members.pop("__story_snapshots__", {})
    expected_asset_snapshots = expected_members.pop("__asset_snapshots__", {})
    for story_id in affected_story_ids:
        current_members = sorted(
            row[0]
            for row in session.query(StoryArticle.article_id).filter_by(story_id=story_id).all()
        )
        if current_members != expected_members.get(story_id, []):
            raise ValueError("Story changed after this correction. Refresh before undoing.")
        story = session.get(Story, story_id)
        expected_story = expected_story_snapshots.get(story_id)
        if expected_story is None:
            if story is not None:
                raise ValueError("Story changed after this correction. Refresh before undoing.")
        elif story is None:
            raise ValueError("Story changed after this correction. Refresh before undoing.")
        else:
            actual_story = {
                "canonical_title": story.canonical_title,
                "topic_keywords_json": story.topic_keywords_json,
                "cluster_method": story.cluster_method,
                "cluster_score": story.cluster_score,
                "article_count": story.article_count,
                "primary_article_id": story.primary_article_id,
                "created_at": story.created_at.isoformat() if story.created_at else None,
                "updated_at": story.updated_at.isoformat() if story.updated_at else None,
            }
            if actual_story != expected_story:
                raise ValueError("Story changed after this correction. Refresh before undoing.")
    current_assets = {
        row.id: {
            "story_id": row.story_id,
            "asset_type": row.asset_type,
            "source_article_id": row.source_article_id,
            "payload_json": row.payload_json,
            "is_selected": row.is_selected,
            "sort_order": row.sort_order,
        }
        for row in session.query(StoryAsset)
        .filter(StoryAsset.story_id.in_(affected_story_ids))
        .order_by(StoryAsset.id)
        .all()
    } if affected_story_ids else {}
    if current_assets != expected_asset_snapshots:
        raise ValueError("Story assets changed after this correction. Refresh before undoing.")
    expected_article_story = json.loads(correction.after_article_story_json or "{}")
    for article_id, expected_story_id in expected_article_story.items():
        article = session.get(IngestedArticle, article_id)
        if article is None or article.story_id != expected_story_id:
            raise ValueError("Article changed after this correction. Refresh before undoing.")
    if expected_feedback is not None:
        article_ids = set(json.loads(correction.article_ids_json or "[]"))
        current_feedback = [
            _feedback_snapshot_payload(row)
            for row in _correction_feedback_scope(
                session,
                affected_story_ids=affected_story_ids,
                article_ids=article_ids,
            )
        ]
        if current_feedback != expected_feedback:
            raise ValueError("Story feedback changed after this correction. Refresh before undoing.")

    before_state = json.loads(correction.before_state_json or "{}")
    session.query(StoryArticle).filter(StoryArticle.story_id.in_(affected_story_ids)).delete(
        synchronize_session=False
    )
    session.query(StoryAsset).filter(StoryAsset.story_id.in_(affected_story_ids)).delete(
        synchronize_session=False
    )
    session.query(Story).filter(Story.id.in_(affected_story_ids)).delete(synchronize_session=False)
    before_article_ids = set(before_state.get("articles", {}))
    feedback_filter = StoryClusterFeedback.correction_id == correction.id
    if affected_story_ids and before_article_ids:
        feedback_filter = feedback_filter | StoryClusterFeedback.story_id.in_(affected_story_ids)
        feedback_filter = feedback_filter | StoryClusterFeedback.separated_article_id.in_(before_article_ids)
    elif affected_story_ids:
        feedback_filter = feedback_filter | StoryClusterFeedback.story_id.in_(affected_story_ids)
    elif before_article_ids:
        feedback_filter = feedback_filter | StoryClusterFeedback.separated_article_id.in_(before_article_ids)
    session.query(StoryClusterFeedback).filter(feedback_filter).delete(synchronize_session=False)
    session.flush()
    session.expire_all()

    for payload in before_state.get("stories", []):
        payload = dict(payload)
        for name in ("created_at", "updated_at"):
            if payload.get(name):
                payload[name] = datetime.fromisoformat(payload[name])
        session.add(Story(**payload))
    for article_id, old_story_id in before_state.get("articles", {}).items():
        article = session.get(IngestedArticle, article_id)
        if article is not None:
            article.story_id = old_story_id
    session.add_all(StoryArticle(**payload) for payload in before_state.get("links", []))
    session.add_all(StoryAsset(**payload) for payload in before_state.get("assets", []))
    for payload in before_state.get("feedback", []):
        payload = dict(payload)
        if payload.get("created_at"):
            payload["created_at"] = datetime.fromisoformat(payload["created_at"])
        session.add(StoryClusterFeedback(**payload))
    correction.active = False
    correction.undone_at = datetime.utcnow()
    session.flush()
    return {"correction_id": correction.id, "action": correction.action}


def merge_articles_into_story(
    session: Session,
    article_ids: List[str],
    *,
    return_correction_id: bool = False,
) -> str | tuple[str, str]:
    if len(article_ids) < 2:
        raise ValueError("At least two articles are required")
    if len(set(article_ids)) != len(article_ids):
        raise ValueError("Duplicate article IDs are not allowed")
    articles = [session.get(IngestedArticle, aid) for aid in article_ids]
    if any(article is None for article in articles):
        raise ValueError("One or more articles were not found")
    articles = [article for article in articles if article is not None]
    existing_story_ids = {article.story_id for article in articles if article.story_id}
    if len(existing_story_ids) == 1 and all(article.story_id for article in articles):
        raise ValueError("Articles are already in the same Story")

    before_state = _capture_cluster_state(session, article_ids)
    correction = _begin_cluster_correction(
        session,
        action="merge",
        article_ids=article_ids,
        before_state=before_state,
    )
    target_story_id = articles[0].story_id
    if not target_story_id:
        primary = articles[0]
        story = Story(
            canonical_title=primary.title or "",
            topic_keywords_json=json.dumps(load_keywords(primary), ensure_ascii=False),
            cluster_method="manual",
            cluster_score=1.0,
            article_count=0,
        )
        session.add(story)
        session.flush()
        target_story_id = story.id

    affected_story_ids = set(existing_story_ids)
    affected_story_ids.add(target_story_id)
    session.query(StoryArticle).filter(StoryArticle.article_id.in_(article_ids)).delete(
        synchronize_session=False
    )
    session.flush()
    for article in articles:
        article.story_id = target_story_id
        session.add(
            StoryArticle(
                story_id=target_story_id,
                article_id=article.id,
                role="related",
                similarity_score=1.0,
            )
        )
    session.flush()
    session.query(StoryClusterFeedback).filter(
        StoryClusterFeedback.active.is_(True),
        StoryClusterFeedback.story_id == target_story_id,
        StoryClusterFeedback.separated_article_id.in_(article_ids),
    ).update({StoryClusterFeedback.active: False}, synchronize_session=False)
    for affected_story_id in affected_story_ids:
        _rebuild_story_after_correction(session, affected_story_id)
    _finish_cluster_correction(session, correction, affected_story_ids)
    return (target_story_id, correction.id) if return_correction_id else target_story_id
