"""Persist knowledge graph nodes and exact name matches."""
from __future__ import annotations

from services.knowledge_graph.catalog import NODE_TYPES, SUBTYPES
from services.knowledge_graph.config import load_knowledge_graph_config
from services.knowledge_graph.normalize import normalize_alias
from src.db.models.knowledge_graph import KgAlias, KgNode, KgResolutionCandidate


def resolve_entity(
    session,
    *,
    node_type: str,
    subtype: str,
    canonical_name: str,
    aliases: list[str],
    summary: str,
) -> str | None:
    if node_type not in NODE_TYPES:
        return None
    subtype = subtype or ""
    allowed = SUBTYPES.get(node_type)
    if allowed is not None and subtype not in allowed:
        return None
    if allowed is None and subtype:
        return None
    name_norm = normalize_alias(canonical_name)
    if not name_norm:
        return None
    min_len = int(load_knowledge_graph_config().get("min_alias_chars", 3))
    existing = _active_by_norm(session, name_norm)
    if existing is not None:
        if existing.node_type == node_type and (existing.subtype or "") == subtype:
            _add_free_aliases(session, existing, aliases, min_len)
            return existing.id
        _record_conflict(session, existing, canonical_name, node_type, subtype)
        return None
    node = KgNode(
        node_type=node_type,
        subtype=subtype,
        canonical_name=canonical_name,
        name_norm=name_norm,
        summary=(summary or "")[:200],
        status="active",
    )
    session.add(node)
    session.flush()
    if len(name_norm) >= min_len:
        _add_alias(session, node.id, canonical_name, name_norm)
    _add_free_aliases(session, node, aliases, min_len)
    return node.id


def _active_by_norm(session, alias_norm: str) -> KgNode | None:
    node = (
        session.query(KgNode)
        .filter_by(status="active", name_norm=alias_norm)
        .one_or_none()
    )
    if node is not None:
        return node
    alias = session.query(KgAlias).filter_by(alias_norm=alias_norm).all()
    for row in alias:
        owner = session.get(KgNode, row.node_id)
        if owner is not None and owner.status == "active":
            return owner
    return None


def _add_free_aliases(session, node: KgNode, aliases: list[str], min_len: int) -> None:
    for raw in aliases:
        norm = normalize_alias(raw)
        if not norm:
            continue
        owner = _active_by_norm(session, norm)
        if len(norm) < min_len:
            if owner is not None and owner.id != node.id:
                _record_conflict(session, owner, raw, node.node_type, node.subtype or "")
            continue
        if owner is None:
            _add_alias(session, node.id, raw, norm)
            continue
        if owner.id == node.id:
            continue
        _record_conflict(session, owner, raw, node.node_type, node.subtype or "")


def _add_alias(session, node_id: str, alias: str, alias_norm: str) -> None:
    session.add(
        KgAlias(node_id=node_id, alias=alias, alias_norm=alias_norm, source="extract")
    )
    session.flush()


def _record_conflict(session, existing: KgNode, proposed_name: str, node_type: str, subtype: str) -> None:
    already = (
        session.query(KgResolutionCandidate)
        .filter_by(
            left_node_id=existing.id,
            proposed_name=proposed_name,
            reason="alias_conflict",
            status="open",
        )
        .one_or_none()
    )
    if already is not None:
        return
    session.add(
        KgResolutionCandidate(
            left_node_id=existing.id,
            right_node_id=None,
            proposed_name=proposed_name,
            proposed_type=node_type,
            proposed_subtype=subtype,
            reason="alias_conflict",
            status="open",
        )
    )
    session.flush()
