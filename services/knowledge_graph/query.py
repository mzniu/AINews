"""Read models for the knowledge graph page."""
from __future__ import annotations

import json
import os

from loguru import logger
from services.knowledge_graph.catalog import RELATION_LABELS
from src.db.models.ingestion import IngestedArticle
from src.db.models.knowledge_graph import KgAlias, KgEdge, KgEdgeEvidence, KgNode, KgResolutionCandidate
from src.utils.shadow_reads import shadow_read_scope


def _batch_mode() -> str:
    mode = os.getenv("AINEWS_KG_BATCH_READS", "on").strip().lower()
    return mode if mode in {"off", "shadow", "on"} else "on"


def _chunks(values: list[str], size: int = 500):
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _search_nodes_legacy(session, *, q: str, node_type: str | None, limit: int) -> list[dict]:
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


def _search_nodes_batched(session, *, q: str, node_type: str | None, limit: int) -> list[dict]:
    limit = min(max(limit, 1), 20)
    query = session.query(KgNode).filter_by(status="active")
    if node_type:
        query = query.filter_by(node_type=node_type)
    rows = query.all()
    needle = (q or "").strip().lower()
    found = []
    page_size = 20
    for start in range(0, len(rows), page_size):
        page = rows[start : start + page_size]
        aliases_by_node: dict[str, list[str]] = {}
        if needle:
            node_ids = [
                node.id
                for node in page
                if needle not in (node.canonical_name or "").lower()
            ]
            for chunk in _chunks(node_ids):
                aliases = (
                    session.query(KgAlias.node_id, KgAlias.alias)
                    .filter(KgAlias.node_id.in_(chunk))
                    .all()
                )
                for node_id, alias in aliases:
                    aliases_by_node.setdefault(node_id, []).append(alias)

        for node in page:
            names = [node.canonical_name or ""]
            names.extend(aliases_by_node.get(node.id, []))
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
                return found
    return found


def search_nodes(session, *, q: str, node_type: str | None, limit: int) -> list[dict]:
    mode = _batch_mode()
    if mode == "off":
        return _search_nodes_legacy(session, q=q, node_type=node_type, limit=limit)
    if mode == "shadow":
        legacy = _search_nodes_legacy(session, q=q, node_type=node_type, limit=limit)
        try:
            with shadow_read_scope(session) as can_compare:
                if can_compare:
                    batched = _search_nodes_batched(session, q=q, node_type=node_type, limit=limit)
                    if batched != legacy:
                        logger.warning("knowledge graph search shadow response mismatch")
        except Exception as exc:
            logger.warning(
                "knowledge graph search shadow candidate failed error_type={}",
                type(exc).__name__,
            )
        return legacy
    return _search_nodes_batched(session, q=q, node_type=node_type, limit=limit)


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


def _load_node_map(session, node_ids: set[str]) -> dict[str, KgNode]:
    result = {}
    for chunk in _chunks(list(node_ids)):
        result.update(
            {node.id: node for node in session.query(KgNode).filter(KgNode.id.in_(chunk)).all()}
        )
    return result


def _neighbor_edges_legacy(session, node_id: str, *, include_proposed: bool) -> list[dict]:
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


def _neighbor_edges_batched(session, node_id: str, *, include_proposed: bool) -> list[dict]:
    rows = (
        session.query(KgEdge)
        .filter((KgEdge.src_id == node_id) | (KgEdge.dst_id == node_id))
        .all()
    )
    edges = [
        edge
        for edge in rows
        if edge.status != "rejected"
        and (include_proposed or edge.status != "proposed")
    ]
    if not edges:
        return []

    node_ids = {node_id for edge in edges for node_id in (edge.src_id, edge.dst_id)}
    nodes = _load_node_map(session, node_ids)
    edge_ids = [edge.id for edge in edges]
    evidence_by_edge: dict[str, list[KgEdgeEvidence]] = {edge_id: [] for edge_id in edge_ids}
    for chunk in _chunks(edge_ids):
        items = (
            session.query(KgEdgeEvidence)
            .filter(KgEdgeEvidence.edge_id.in_(chunk))
            .all()
        )
        for item in items:
            evidence_by_edge[item.edge_id].append(item)
    article_ids = {
        item.article_id
        for items in evidence_by_edge.values()
        for item in items
    }
    articles = {}
    for chunk in _chunks(list(article_ids)):
        articles.update(
            {
                article.id: article
                for article in session.query(IngestedArticle)
                .filter(IngestedArticle.id.in_(chunk))
                .all()
            }
        )

    result = []
    for edge in edges:
        evidence = []
        for item in evidence_by_edge[edge.id]:
            article = articles.get(item.article_id)
            evidence.append(
                {
                    "article_id": item.article_id,
                    "title": article.title if article is not None else "",
                    "span": item.span,
                }
            )
        src = nodes.get(edge.src_id)
        dst = nodes.get(edge.dst_id)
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


def neighbor_edges(session, node_id: str, *, include_proposed: bool) -> list[dict]:
    mode = _batch_mode()
    if mode == "off":
        return _neighbor_edges_legacy(session, node_id, include_proposed=include_proposed)
    if mode == "shadow":
        legacy = _neighbor_edges_legacy(session, node_id, include_proposed=include_proposed)
        try:
            with shadow_read_scope(session) as can_compare:
                if can_compare:
                    batched = _neighbor_edges_batched(session, node_id, include_proposed=include_proposed)
                    if batched != legacy:
                        logger.warning("knowledge graph neighbor shadow response mismatch node_id={}", node_id)
        except Exception as exc:
            logger.warning(
                "knowledge graph neighbor shadow candidate failed node_id={} error_type={}",
                node_id,
                type(exc).__name__,
            )
        return legacy
    return _neighbor_edges_batched(session, node_id, include_proposed=include_proposed)


def graph_snapshot(session, *, include_proposed: bool, limit: int = 400) -> dict:
    limit = min(max(int(limit), 1), 400)
    active = session.query(KgNode).filter_by(status="active")
    total = active.count()
    nodes = active.limit(limit).all()
    ids = {node.id for node in nodes}
    edges = []
    for edge in session.query(KgEdge).all():
        if edge.src_id not in ids or edge.dst_id not in ids:
            continue
        if edge.status == "rejected":
            continue
        if edge.status == "proposed" and not include_proposed:
            continue
        src = session.get(KgNode, edge.src_id)
        dst = session.get(KgNode, edge.dst_id)
        edges.append(
            {
                "id": edge.id,
                "relation": edge.relation,
                "relation_label": RELATION_LABELS.get(edge.relation, edge.relation),
                "status": edge.status,
                "src_id": edge.src_id,
                "dst_id": edge.dst_id,
                "src_name": src.canonical_name if src is not None else "",
                "dst_name": dst.canonical_name if dst is not None else "",
            }
        )
    return {
        "nodes": [
            {
                "id": node.id,
                "node_type": node.node_type,
                "subtype": node.subtype or "",
                "canonical_name": node.canonical_name,
            }
            for node in nodes
        ],
        "edges": edges,
        "truncated": total > len(nodes),
    }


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
