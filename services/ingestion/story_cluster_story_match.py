"""Story-level clustering: match new articles against story profile + top members."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session
from loguru import logger

from services.ingestion.story_cluster import load_keywords
from services.ingestion.story_cluster_scoring import PairMatchResult, evaluate_pair_match
from src.db.models.ingestion import IngestedArticle, Story, StoryArticle
from src.utils.shadow_reads import shadow_read_scope


@dataclass
class StoryRepresentative:
    """Lightweight article-shaped profile for pairwise scoring."""

    title: str
    summary: str
    content_text: str
    keywords: list[str]
    theme: str | None = None
    industry_id: str = "tech/ai"


def _proxy_article(rep: StoryRepresentative, *, suffix: str) -> IngestedArticle:
    return IngestedArticle(
        source_id="__story_rep__",
        canonical_url=f"story-rep://{suffix}",
        title=rep.title,
        summary=rep.summary,
        content_text=rep.content_text,
        keywords_json=json.dumps(rep.keywords, ensure_ascii=False),
        theme=rep.theme,
        industry_id=rep.industry_id,
        status="fetched",
    )


def build_story_representative(
    story: Story,
    members: list[IngestedArticle],
) -> StoryRepresentative:
    primary = None
    if story.primary_article_id:
        primary = next((a for a in members if a.id == story.primary_article_id), None)
    if primary is None and members:
        primary = members[0]

    title = (story.canonical_title or "").strip() or (primary.title if primary else "")
    summary = (primary.summary or "")[:500] if primary else ""
    content_parts: list[str] = []
    if primary and primary.content_text:
        content_parts.append(primary.content_text[:600])
    for member in members[:3]:
        if primary and member.id == primary.id:
            continue
        if member.title and member.title != title:
            content_parts.append(member.title)
        if member.summary:
            content_parts.append(member.summary[:200])
    try:
        story_kw = json.loads(story.topic_keywords_json or "[]")
        keywords = [str(x) for x in story_kw] if isinstance(story_kw, list) else []
    except json.JSONDecodeError:
        keywords = []
    if primary:
        merged = {k.lower(): k for k in keywords}
        for kw in load_keywords(primary):
            merged.setdefault(kw.lower(), kw)
        keywords = list(merged.values())[:24]

    return StoryRepresentative(
        title=title,
        summary=summary,
        content_text="\n".join(content_parts)[:1200],
        keywords=keywords,
        theme=primary.theme if primary else None,
        industry_id=primary.industry_id if primary else "tech/ai",
    )


def load_story_members(
    session: Session,
    story_id: str,
    *,
    max_members: int = 5,
) -> list[IngestedArticle]:
    links = (
        session.query(StoryArticle)
        .filter_by(story_id=story_id)
        .order_by(StoryArticle.similarity_score.desc())
        .all()
    )
    story = session.get(Story, story_id)
    ordered_ids: list[str] = []
    if story and story.primary_article_id:
        ordered_ids.append(story.primary_article_id)
    for link in links:
        if link.article_id not in ordered_ids:
            ordered_ids.append(link.article_id)
    members: list[IngestedArticle] = []
    for article_id in ordered_ids[: max(1, max_members)]:
        row = session.get(IngestedArticle, article_id)
        if row is not None:
            members.append(row)
    return members


def _load_story_data_batch_details(
    session: Session,
    story_ids: list[str],
    *,
    max_members: int = 5,
) -> tuple[dict[str, Story], dict[str, list[IngestedArticle]], set[str]]:
    """Load batched members and identify stories whose score ties need legacy ordering."""
    ordered_story_ids = list(dict.fromkeys(story_ids))
    result = {story_id: [] for story_id in ordered_story_ids}
    if not ordered_story_ids:
        return {}, result, set()

    batch_size = 500
    stories: dict[str, Story] = {}
    links_by_story: dict[str, list[StoryArticle]] = {
        story_id: [] for story_id in ordered_story_ids
    }
    for start in range(0, len(ordered_story_ids), batch_size):
        chunk = ordered_story_ids[start : start + batch_size]
        stories.update(
            {
                story.id: story
                for story in session.query(Story).filter(Story.id.in_(chunk)).all()
            }
        )
        links = (
            session.query(StoryArticle)
            .filter(StoryArticle.story_id.in_(chunk))
            .order_by(StoryArticle.story_id, StoryArticle.similarity_score.desc())
            .all()
        )
        for link in links:
            links_by_story[link.story_id].append(link)

    capped_ids: dict[str, list[str]] = {}
    all_article_ids: list[str] = []
    member_limit = max(1, max_members)
    tied_story_ids: set[str] = set()
    for story_id in ordered_story_ids:
        story = stories.get(story_id)
        ordered_ids: list[str] = []
        if story and story.primary_article_id:
            ordered_ids.append(story.primary_article_id)
        story_links = links_by_story[story_id]
        # The legacy per-story query orders only by score. When equal scores
        # appear near the member cap, SQL may return tied rows in a different
        # order in the batched query. Re-run that story through the legacy
        # query below so representative selection keeps its original ordering.
        seen_scores = set()
        for link in story_links[: member_limit + 2]:
            score = link.similarity_score
            if score in seen_scores:
                tied_story_ids.add(story_id)
                break
            seen_scores.add(score)
        for link in story_links:
            if link.article_id not in ordered_ids:
                ordered_ids.append(link.article_id)
        selected_ids = ordered_ids[:member_limit]
        capped_ids[story_id] = selected_ids
        all_article_ids.extend(selected_ids)

    article_map: dict[str, IngestedArticle] = {}
    distinct_article_ids = list(dict.fromkeys(all_article_ids))
    for start in range(0, len(distinct_article_ids), batch_size):
        chunk = distinct_article_ids[start : start + batch_size]
        article_map.update(
            {
                article.id: article
                for article in session.query(IngestedArticle)
                .filter(IngestedArticle.id.in_(chunk))
                .all()
            }
        )

    for story_id, selected_ids in capped_ids.items():
        result[story_id] = [
            article_map[article_id]
            for article_id in selected_ids
            if article_id in article_map
        ]
    return stories, result, tied_story_ids


def load_story_data_batch(
    session: Session,
    story_ids: list[str],
    *,
    max_members: int = 5,
) -> tuple[dict[str, Story], dict[str, list[IngestedArticle]]]:
    """Load stories and their ordered, capped members with batched SQL."""
    stories, members_by_story, tied_story_ids = _load_story_data_batch_details(
        session,
        story_ids,
        max_members=max_members,
    )
    for story_id in tied_story_ids:
        members_by_story[story_id] = load_story_members(
            session,
            story_id,
            max_members=max_members,
        )
    return stories, members_by_story


def _load_story_data_legacy(
    session: Session,
    story_ids: list[str],
    *,
    max_members: int,
) -> tuple[dict[str, Story], dict[str, list[IngestedArticle]]]:
    stories: dict[str, Story] = {}
    members: dict[str, list[IngestedArticle]] = {}
    for story_id in dict.fromkeys(story_ids):
        story = session.get(Story, story_id)
        if story is None:
            continue
        stories[story_id] = story
        members[story_id] = load_story_members(
            session,
            story_id,
            max_members=max_members,
        )
    return stories, members


def story_match_batch_mode() -> str:
    mode = os.getenv("AINEWS_STORY_MATCH_BATCH_READS", "on").strip().lower()
    return mode if mode in {"off", "shadow", "on"} else "on"


def load_story_data(
    session: Session,
    story_ids: list[str],
    *,
    max_members: int = 5,
) -> tuple[dict[str, Story], dict[str, list[IngestedArticle]]]:
    """Load matching story data with an opt-in legacy rollback and shadow mode."""
    mode = story_match_batch_mode()
    if mode == "off":
        return _load_story_data_legacy(session, story_ids, max_members=max_members)

    if mode == "shadow":
        legacy = _load_story_data_legacy(session, story_ids, max_members=max_members)
        try:
            with shadow_read_scope(session) as can_compare:
                if can_compare:
                    batched = load_story_data_batch(session, story_ids, max_members=max_members)
                    mismatches = 0
                    if set(batched[0]) != set(legacy[0]):
                        mismatches += len(set(batched[0]) ^ set(legacy[0])) or 1
                    for story_id in set(batched[1]) | set(legacy[1]):
                        batched_ids = [row.id for row in batched[1].get(story_id, [])]
                        legacy_ids = [row.id for row in legacy[1].get(story_id, [])]
                        if batched_ids != legacy_ids:
                            mismatches += 1
                    if mismatches:
                        logger.warning("story member batch shadow mismatches={}", mismatches)
        except Exception as exc:
            logger.warning(
                "story member batch shadow candidate failed error_type={}",
                type(exc).__name__,
            )
        return legacy
    return load_story_data_batch(session, story_ids, max_members=max_members)


def evaluate_article_vs_story(
    article: IngestedArticle,
    story: Story,
    members: list[IngestedArticle],
    *,
    config: dict[str, Any],
) -> PairMatchResult:
    """Best pairwise match score between article and story rep / members."""
    story_cfg = config.get("story_match") or {}
    compare_rep = bool(story_cfg.get("compare_representative", True))
    max_members = int(story_cfg.get("max_members", 5))
    capped = members[: max(1, max_members)]

    def _prefer(left: PairMatchResult, right: PairMatchResult) -> PairMatchResult:
        if left.should_match != right.should_match:
            return left if left.should_match else right
        return left if left.blended_score >= right.blended_score else right

    best: PairMatchResult | None = None
    if compare_rep:
        rep = build_story_representative(story, members or capped)
        proxy = _proxy_article(rep, suffix=story.id)
        best = evaluate_pair_match(article, proxy, config=config)

    for member in capped:
        if member.id == article.id:
            continue
        candidate = evaluate_pair_match(article, member, config=config)
        best = _prefer(candidate, best) if best is not None else candidate

    if best is None:
        return PairMatchResult(
            should_match=False,
            final_score=0.0,
            rule_score=0.0,
            embedding_score=0.0,
            blended_score=0.0,
            cluster_method="rule",
        )
    return best


def collect_story_ids_from_articles(articles: list[IngestedArticle]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for row in articles:
        if row.story_id and row.story_id not in seen:
            seen.add(row.story_id)
            ordered.append(row.story_id)
    return ordered
