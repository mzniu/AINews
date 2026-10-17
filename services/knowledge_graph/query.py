"""Read models for the knowledge graph page."""
from __future__ import annotations

import json

from services.knowledge_graph.catalog import RELATION_LABELS
from src.db.models.ingestion import IngestedArticle
from src.db.models.knowledge_graph import KgAlias, KgEdge, KgEdgeEvidence, KgNode, KgResolutionCandidate


def search_nodes(session, *, q: str, node_type: str | None, limit: int) -> list[dict]:
    limit = min(max(limit, 1), 20)
    rows = session.query(KgNode).filter_by(status="active")
    if node_type:
        rows = rows.filter_by(node_type=node_type)
    found = []
    needle = (q or "").strip().lower()
    for node in rows.all():
        names = [node.canonical_name or ""]
        names.extend(row.alias for row in session.query(KgAlias).filter_by(node_id=node.id).all())
        if needle and not any(needle in name.lower() for name in names if name):
            continue
        found.append(
            {
                "id": node.id,
                "node_type": node.node_type,
                "subtype": node.subtype or "",
                "canonical_name": node.canonical_name,
            }
        )
        if len(found) >= limit:
            break
    return found


def get_node_detail(session, node_id: str) -> dict | None:
    node = session.get(KgNode, node_id)
    if node is None or node.status != "active":
        return None
    aliases = [
        {"id": row.id, "alias": row.alias, "source": row.source}
        for row in session.query(KgAlias).filter_by(node_id=node.id).all()
    ]
    return {
        "id": node.id,
        "node_type": node.node_type,
        "subtype": node.subtype or "",
        "canonical_name": node.canonical_name,
        "summary": node.summary or "",
        "aliases": aliases,
        "edges": neighbor_edges(session, node.id, include_proposed=True),
    }


def neighbor_edges(session, node_id: str, *, include_proposed: bool) -> list[dict]:
    rows = (
        session.query(KgEdge)
        .filter((KgEdge.src_id == node_id) | (KgEdge.dst_id == node_id))
        .all()
    )
    result = []
    for edge in rows:
        if edge.status == "rejected":
            continue
        if edge.status == "proposed" and not include_proposed:
            continue
        src = session.get(KgNode, edge.src_id)
        dst = session.get(KgNode, edge.dst_id)
        evidence = []
        for item in session.query(KgEdgeEvidence).filter_by(edge_id=edge.id).all():
            article = session.get(IngestedArticle, item.article_id)
            evidence.append(
                {
                    "article_id": item.article_id,
                    "title": article.title if article is not None else "",
                    "span": item.span,
                }
            )
        result.append(
            {
                "id": edge.id,
                "relation": edge.relation,
                "relation_label": RELATION_LABELS.get(edge.relation, edge.relation),
                "status": edge.status,
                "src_id": edge.src_id,
                "dst_id": edge.dst_id,
                "src_name": src.canonical_name if src is not None else "",
                "dst_name": dst.canonical_name if dst is not None else "",
                "props": json.loads(edge.props_json or "{}"),
                "evidence": evidence,
            }
        )
    return result


def list_candidates(session, *, status: str) -> list[dict]:
    rows = session.query(KgResolutionCandidate).filter_by(status=status).all()
    return [
        {
            "id": row.id,
            "left_node_id": row.left_node_id,
            "right_node_id": row.right_node_id,
            "proposed_name": row.proposed_name,
            "proposed_type": row.proposed_type,
            "reason": row.reason,
            "cosine": row.cosine,
            "status": row.status,
        }
        for row in rows
    ]
