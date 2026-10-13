"""Story-level clustering: match new articles against story profile + top members."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from services.ingestion.story_cluster import load_keywords
from services.ingestion.story_cluster_scoring import PairMatchResult, evaluate_pair_match
from src.db.models.ingestion import IngestedArticle, Story, StoryArticle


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
