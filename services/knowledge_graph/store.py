"""Persist knowledge graph nodes and exact name matches."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from services.knowledge_graph.catalog import NODE_TYPES, RELATION_LABELS, RELATIONS, SUBTYPES
from services.knowledge_graph.config import load_knowledge_graph_config
from services.knowledge_graph.normalize import normalize_alias
from src.db.models.ingestion import IngestedArticle
from src.db.models.knowledge_graph import (
    KgAlias,
    KgEdge,
    KgEdgeEvidence,
    KgMention,
    KgNode,
    KgResolutionCandidate,
)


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


_PROP_KEYS = ("occurred_on", "amount", "currency", "quantity", "unit", "role")


def input_text(title: str, summary: str, content: str) -> str:
    return f"{title or ''}\n{summary or ''}\n{(content or '')[:4000]}"


def build_extract_prompt(title: str, summary: str, content: str) -> str:
    types = ", ".join(NODE_TYPES)
    relations = ", ".join(RELATIONS)
    return (
        "从下面的资讯中抽出产业节点和关系，只输出一个 JSON 对象，不要解释。"
        "必须使用这些字段名：nodes[].temp_id、nodes[].node_type、nodes[].subtype、"
        "nodes[].canonical_name、nodes[].aliases、edges[].src、edges[].dst、"
        "edges[].relation、edges[].span、edges[].confidence。"
        f"node_type 只能是：{types}。"
        "organization 的 subtype 用 company、lab、university、regulator、fund、media、other 之一。"
        "event 的 subtype 用 release、funding、personnel、acquisition、incident、lawsuit、open_source、policy_action、other 之一。"
        f"relation 只能是：{relations}。confidence 只能是 high 或 low。"
        "aliases 和 span 必须是原文里的连续文字。\n"
        '{"nodes":[{"temp_id":"n1","node_type":"person","subtype":"","canonical_name":"蒂姆·库克","aliases":["库克"]}],'
        '"edges":[{"src":"n1","dst":"n2","relation":"employed_by","confidence":"high","span":"库克担任苹果"}]}'
        "\n\n"
        f"{input_text(title, summary, content)}"
    )


def _coerce_payload(payload: dict) -> dict:
    """Accept the closed schema and the looser id/type/name shape models actually return."""
    if not isinstance(payload, dict):
        return {"nodes": [], "edges": []}
    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list):
        raw_nodes = payload.get("entities") if isinstance(payload.get("entities"), list) else []
    raw_edges = payload.get("edges")
    if not isinstance(raw_edges, list):
        for key in ("relations", "relationships"):
            if isinstance(payload.get(key), list):
                raw_edges = payload[key]
                break
        else:
            raw_edges = []
    nodes = [_coerce_node(item) for item in raw_nodes if isinstance(item, dict)]
    edges = [_coerce_edge(item) for item in raw_edges if isinstance(item, dict)]
    return {"nodes": nodes, "edges": edges}


def _coerce_node(item: dict) -> dict:
    node_type = str(item.get("node_type") or item.get("type") or "").strip()
    subtype = str(item.get("subtype") or "").strip()
    allowed = SUBTYPES.get(node_type)
    if allowed is not None and not subtype and "other" in allowed:
        subtype = "other"
    return {
        "temp_id": str(item.get("temp_id") or item.get("id") or item.get("name") or ""),
        "node_type": node_type,
        "subtype": subtype,
        "canonical_name": str(item.get("canonical_name") or item.get("name") or item.get("label") or ""),
        "aliases": list(item.get("aliases") or []),
        "summary": str(item.get("summary") or ""),
    }


def _coerce_edge(item: dict) -> dict:
    relation = str(item.get("relation") or item.get("predicate") or item.get("rel") or "").strip()
    if not relation:
        relation = str(item.get("type") or item.get("label") or "").strip()
    relation = _RELATION_BY_LABEL.get(relation, relation)
    confidence = str(item.get("confidence") or "low").strip().lower()
    if confidence not in {"high", "low"}:
        confidence = "low"
    return {
        "src": _first_text(item, "src", "source", "from", "subject"),
        "dst": _first_text(item, "dst", "target", "to", "object"),
        "relation": relation,
        "confidence": confidence,
        "span": _first_text(item, "span", "evidence", "quote", "text"),
        "props": item.get("props") if isinstance(item.get("props"), dict) else {},
    }


def _first_text(item: dict, *keys: str) -> str:
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


_RELATION_BY_LABEL = {label: key for key, label in RELATION_LABELS.items()}


def apply_extraction(session, article, payload: dict) -> dict:
    source = input_text(article.title or "", article.summary or "", article.content_text or "")
    payload = _coerce_payload(payload)
    nodes = payload["nodes"]
    edges = payload["edges"]
    resolved: dict[str, str] = {}
    event_cache: dict[tuple, str] = {}
    for item in nodes:
        if not isinstance(item, dict) or item.get("node_type") == "event":
            continue
        node_id = resolve_entity(
            session,
            node_type=str(item.get("node_type") or ""),
            subtype=str(item.get("subtype") or ""),
            canonical_name=str(item.get("canonical_name") or ""),
            aliases=list(item.get("aliases") or []),
            summary=str(item.get("summary") or ""),
        )
        if node_id:
            temp_id = str(item.get("temp_id") or "")
            if temp_id:
                resolved[temp_id] = node_id
            name = str(item.get("canonical_name") or "")
            if name:
                resolved[name] = node_id
    for item in nodes:
        if not isinstance(item, dict) or item.get("node_type") != "event":
            continue
        temp_id = str(item.get("temp_id") or "")
        node_id = _resolve_event(session, article, item, edges, resolved, source, event_cache)
        if node_id and temp_id:
            resolved[temp_id] = node_id
        if node_id and item.get("canonical_name"):
            resolved[str(item["canonical_name"])] = node_id
    accepted = proposed = dropped = 0
    for item in edges:
        if not isinstance(item, dict):
            dropped += 1
            continue
        outcome = _apply_edge(session, article, item, resolved, source)
        if outcome == "accepted":
            accepted += 1
        elif outcome == "proposed":
            proposed += 1
        else:
            dropped += 1
    for node_id in set(resolved.values()):
        _mention(session, article, node_id)
    return {
        "nodes": len(set(resolved.values())),
        "accepted_edges": accepted,
        "proposed_edges": proposed,
        "dropped_edges": dropped,
    }


def _resolve_event(session, article, item: dict, edges: list, resolved: dict[str, str], source: str, cache: dict) -> str | None:
    subtype = str(item.get("subtype") or "")
    if subtype not in SUBTYPES["event"]:
        return None
    temp_id = str(item.get("temp_id") or "")
    participants: list[str] = []
    dates: list[str] = []
    for edge in edges:
        if not isinstance(edge, dict) or edge.get("relation") != "involves":
            continue
        if str(edge.get("src") or "") != temp_id:
            continue
        span = str(edge.get("span") or "")
        if span and span not in source:
            continue
        other = resolved.get(str(edge.get("dst") or ""))
        if other:
            participants.append(other)
        occurred = str((edge.get("props") or {}).get("occurred_on") or "")
        if len(occurred) >= 10:
            dates.append(occurred[:10])
    day = min(dates) if dates else _article_day(article)
    key = (subtype, tuple(sorted(set(participants))), day)
    if key in cache:
        return cache[key]
    for event in (
        session.query(KgNode)
        .filter_by(node_type="event", source_article_id=article.id, subtype=subtype, status="active")
        .all()
    ):
        if _event_identity(session, event) == key:
            cache[key] = event.id
            return event.id
    name = str(item.get("canonical_name") or "事件")
    event = KgNode(
        node_type="event",
        subtype=subtype,
        canonical_name=name,
        name_norm=normalize_alias(name) or name,
        summary=str(item.get("summary") or "")[:200],
        status="active",
        source_article_id=article.id,
    )
    session.add(event)
    session.flush()
    cache[key] = event.id
    return event.id


def _article_day(article) -> str:
    if getattr(article, "published_at", None) is not None:
        return article.published_at.date().isoformat()
    return datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()


def _event_identity(session, event: KgNode):
    participants = []
    day = ""
    for edge in session.query(KgEdge).filter_by(src_id=event.id, relation="involves").all():
        participants.append(edge.dst_id)
        props = json.loads(edge.props_json or "{}")
        occurred = str(props.get("occurred_on") or "")
        if occurred:
            day = occurred[:10]
    if not day and event.source_article_id:
        article = session.get(IngestedArticle, event.source_article_id)
        if article is not None:
            day = _article_day(article)
    return (event.subtype, tuple(sorted(set(participants))), day)


def _apply_edge(session, article, item: dict, resolved: dict[str, str], source: str) -> str:
    relation = str(item.get("relation") or "")
    if relation not in RELATIONS:
        return "dropped"
    span = str(item.get("span") or "")
    if not span or span not in source:
        return "dropped"
    src_id = resolved.get(str(item.get("src") or ""))
    dst_id = resolved.get(str(item.get("dst") or ""))
    if not src_id or not dst_id:
        return "dropped"
    src = session.get(KgNode, src_id)
    dst = session.get(KgNode, dst_id)
    if src is None or dst is None or not _endpoints_allowed(src, dst, relation):
        return "dropped"
    if relation == "competes_with":
        if src.node_type != dst.node_type:
            return "dropped"
        if src.id > dst.id:
            src, dst = dst, src
    if relation == "succeeds" and src.node_type != dst.node_type:
        return "dropped"
    props = _clean_props(item.get("props") or {})
    date_bucket = str(props.get("occurred_on") or "")[:10]
    amount = "" if props.get("amount") in (None, "") else str(props["amount"])
    existing = _find_edge(session, src.id, dst.id, relation, date_bucket, amount)
    if existing is None:
        confidence = str(item.get("confidence") or "low")
        status = "accepted" if confidence == "high" else "proposed"
        existing = KgEdge(
            src_id=src.id,
            dst_id=dst.id,
            relation=relation,
            props_json=json.dumps(props, ensure_ascii=False),
            date_bucket=date_bucket,
            status=status,
            confidence=confidence,
        )
        session.add(existing)
        session.flush()
    _add_evidence(session, existing.id, article.id, span[:240])
    return existing.status if existing.status in {"accepted", "proposed"} else "dropped"


def _endpoints_allowed(src: KgNode, dst: KgNode, relation: str) -> bool:
    src_ok, dst_ok = RELATIONS[relation]
    if relation == "involves" and dst.node_type == "event":
        return False
    return _type_ok(src.node_type, src_ok) and _type_ok(dst.node_type, dst_ok)


def _type_ok(node_type: str, allowed: tuple[str, ...]) -> bool:
    return "*" in allowed or node_type in allowed


def _clean_props(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    return {key: raw[key] for key in _PROP_KEYS if key in raw and raw[key] not in (None, "")}


def _find_edge(session, src_id: str, dst_id: str, relation: str, date_bucket: str, amount: str):
    rows = (
        session.query(KgEdge)
        .filter_by(src_id=src_id, dst_id=dst_id, relation=relation, date_bucket=date_bucket)
        .all()
    )
    for row in rows:
        props = json.loads(row.props_json or "{}")
        current = "" if props.get("amount") in (None, "") else str(props.get("amount"))
        if current == amount:
            return row
    return None


def _add_evidence(session, edge_id: str, article_id: str, span: str) -> None:
    exists = (
        session.query(KgEdgeEvidence)
        .filter_by(edge_id=edge_id, article_id=article_id)
        .one_or_none()
    )
    if exists is not None:
        return
    session.add(
        KgEdgeEvidence(
            edge_id=edge_id,
            article_id=article_id,
            span=span,
            extractor="kg-extract-v1",
        )
    )
    session.flush()


def _mention(session, article, node_id: str) -> None:
    exists = (
        session.query(KgMention).filter_by(article_id=article.id, node_id=node_id).one_or_none()
    )
    if exists is not None:
        exists.method = "extract"
        return
    session.add(
        KgMention(
            article_id=article.id,
            node_id=node_id,
            industry_id=article.industry_id or "",
            method="extract",
        )
    )
    session.flush()


def merge_nodes(session, node_id: str, into_id: str) -> str:
    source = session.get(KgNode, node_id)
    if source is None:
        raise LookupError(node_id)
    if source.status != "active":
        raise ValueError("source is not active")
    target = _final_active(session, into_id)
    if source.id == target.id:
        raise ValueError("cannot merge a node into itself")
    if source.node_type != target.node_type or (source.subtype or "") != (target.subtype or ""):
        raise ValueError("type mismatch")
    target_norms = {
        row.alias_norm for row in session.query(KgAlias).filter_by(node_id=target.id).all()
    }
    target_norms.add(target.name_norm)
    for alias in session.query(KgAlias).filter_by(node_id=source.id).all():
        if alias.alias_norm in target_norms:
            session.delete(alias)
        else:
            alias.node_id = target.id
            target_norms.add(alias.alias_norm)
    for edge in session.query(KgEdge).filter((KgEdge.src_id == source.id) | (KgEdge.dst_id == source.id)).all():
        if edge.src_id == source.id:
            edge.src_id = target.id
        if edge.dst_id == source.id:
            edge.dst_id = target.id
    session.flush()
    _fold_duplicate_edges(session)
    for mention in session.query(KgMention).filter_by(node_id=source.id).all():
        existing = (
            session.query(KgMention)
            .filter_by(article_id=mention.article_id, node_id=target.id)
            .one_or_none()
        )
        if existing is None:
            mention.node_id = target.id
        else:
            session.delete(mention)
    for candidate in session.query(KgResolutionCandidate).filter_by(status="open").all():
        if source.id in {candidate.left_node_id, candidate.right_node_id}:
            candidate.status = "merged"
    source.status = "merged"
    source.merged_into_id = target.id
    session.flush()
    return target.id


def reject_edge(session, edge_id: str) -> None:
    edge = session.get(KgEdge, edge_id)
    if edge is None:
        raise LookupError(edge_id)
    edge.status = "rejected"
    session.flush()


def dismiss_candidate(session, candidate_id: str) -> None:
    row = session.get(KgResolutionCandidate, candidate_id)
    if row is None:
        raise LookupError(candidate_id)
    row.status = "dismissed"
    session.flush()


def _final_active(session, node_id: str) -> KgNode:
    node = session.get(KgNode, node_id)
    seen = 0
    while node is not None and node.status == "merged":
        seen += 1
        if seen > 5 or not node.merged_into_id:
            raise ValueError("merge chain")
        node = session.get(KgNode, node.merged_into_id)
    if node is None or node.status != "active":
        raise LookupError(node_id)
    return node


def _fold_duplicate_edges(session) -> None:
    groups: dict[tuple, list] = {}
    for edge in session.query(KgEdge).all():
        props = json.loads(edge.props_json or "{}")
        amount = "" if props.get("amount") in (None, "") else str(props.get("amount"))
        key = (edge.src_id, edge.dst_id, edge.relation, edge.date_bucket or "", amount)
        groups.setdefault(key, []).append(edge)
    for group in groups.values():
        if len(group) < 2:
            continue
        keep = group[0]
        for extra in group[1:]:
            for evidence in session.query(KgEdgeEvidence).filter_by(edge_id=extra.id).all():
                clash = (
                    session.query(KgEdgeEvidence)
                    .filter_by(edge_id=keep.id, article_id=evidence.article_id)
                    .one_or_none()
                )
                if clash is None:
                    evidence.edge_id = keep.id
                else:
                    session.delete(evidence)
            session.delete(extra)
    session.flush()

