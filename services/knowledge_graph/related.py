"""Read-only related stories for a premium material pack."""
from __future__ import annotations

from sqlalchemy.orm import Session

from services.knowledge_graph.catalog import RELATION_LABELS
from src.db.models.ingestion import IngestedArticle, Story, StoryArticle
from src.db.models.knowledge_graph import KgEdge, KgEdgeEvidence, KgMention, KgNode


def related_stories(
    session: Session,
    *,
    article_ids: list[str],
    limit: int = 5,
    seed_node_ids: list[str] | None = None,
) -> list[dict]:
    if seed_node_ids:
        seeds = []
        for node_id in seed_node_ids:
            node = session.get(KgNode, node_id)
            if node is None or node.status != "active" or node.id in seeds:
                continue
            seeds.append(node.id)
        if not seeds:
            return []
    else:
        if not article_ids:
            return []
        mentions = (
            session.query(KgMention)
            .filter(KgMention.article_id.in_(article_ids))
            .all()
        )
        counts: dict[str, int] = {}
        for mention in mentions:
            node = session.get(KgNode, mention.node_id)
            if node is None or node.status != "active":
                continue
            counts[node.id] = counts.get(node.id, 0) + 1
        seeds = [node_id for node_id, _count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:8]]
        if not seeds:
            return []
    seed_set = set(seeds)
    neighbors: set[str] = set()
    edges = []
    for edge in session.query(KgEdge).filter(KgEdge.status == "accepted").all():
        if edge.src_id in seed_set and edge.dst_id not in seed_set:
            other = edge.dst_id
        elif edge.dst_id in seed_set and edge.src_id not in seed_set:
            other = edge.src_id
        else:
            continue
        node = session.get(KgNode, other)
        if node is None or node.status != "active":
            continue
        neighbors.add(other)
        edges.append(edge)
    wanted = seed_set | neighbors
    source_story_ids = {
        article.story_id
        for article in session.query(IngestedArticle).filter(IngestedArticle.id.in_(article_ids)).all()
        if article.story_id
    }
    other_mentions = session.query(KgMention).filter(KgMention.node_id.in_(wanted)).all()
    by_story: dict[str, set[str]] = {}
    for mention in other_mentions:
        article = session.get(IngestedArticle, mention.article_id)
        if article is None or not article.story_id or article.story_id in source_story_ids:
            continue
        node = session.get(KgNode, mention.node_id)
        if node is None or node.status != "active" or node.id not in wanted:
            continue
        by_story.setdefault(article.story_id, set()).add(node.id)
    ranked = []
    for story_id, node_ids in by_story.items():
        story = session.get(Story, story_id)
        if story is None:
            continue
        direct_ids = node_ids & seed_set
        ranked.append((len(node_ids), len(direct_ids), story.updated_at, story, node_ids, direct_ids))
    ranked.sort(key=lambda item: (item[0], item[1], item[2] or item[3].created_at), reverse=True)
    rows = []
    for _shared, _direct, _updated, story, node_ids, direct_ids in ranked[:limit]:
        neighbor_ids = node_ids - seed_set
        if neighbor_ids:
            edge = next((item for item in edges if item.src_id in neighbor_ids or item.dst_id in neighbor_ids), None)
            node = session.get(KgNode, next(iter(neighbor_ids)))
            span = ""
            label = ""
            if edge is not None:
                label = RELATION_LABELS.get(edge.relation, edge.relation)
                evidence = session.query(KgEdgeEvidence).filter_by(edge_id=edge.id).first()
                span = evidence.span if evidence is not None else ""
            reason = " ".join(part for part in (node.canonical_name if node else "", label, span) if part)
            direct = False
        else:
            node = session.get(KgNode, next(iter(direct_ids)))
            reason = f"{node.canonical_name if node else ''} 直接同提及".strip()
            direct = True
        rows.append({
            "story_id": story.id,
            "title": story.canonical_title,
            "reason": reason,
            "shared_node_ids": sorted(node_ids),
            "direct": direct,
            "updated_at": story.updated_at,
        })
    return rows
