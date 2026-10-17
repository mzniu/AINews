"""Vector similarity candidates. Automatic merges are intentionally absent."""
from __future__ import annotations

import math

from sqlalchemy import text
from sqlalchemy.engine import Engine

from services.knowledge_graph.config import load_knowledge_graph_config
from src.db.engine import is_sqlite_url
from src.db.models.knowledge_graph import KgAlias, KgNode, KgResolutionCandidate


def cosine(left: list[float], right: list[float]) -> float:
    denom = math.sqrt(sum(x * x for x in left)) * math.sqrt(sum(y * y for y in right))
    if denom == 0:
        return 0.0
    return sum(x * y for x, y in zip(left, right)) / denom


def embedding_text(node: KgNode, aliases: list[str]) -> str:
    lines = [node.node_type, node.subtype or "", node.canonical_name, node.summary or ""]
    lines.extend(aliases)
    return "\n".join(lines)


def record_vector_candidates(session, node: KgNode, vector: list[float], neighbors: list[tuple[str, list[float]]]) -> int:
    if node is None or node.node_type == "event" or node.status != "active":
        return 0
    threshold = float(load_knowledge_graph_config()["embedding"]["candidate_cosine"])
    written = 0
    for other_id, other_vector in neighbors:
        if other_id == node.id:
            continue
        other = session.get(KgNode, other_id)
        if (
            other is None
            or other.status != "active"
            or other.node_type != node.node_type
            or (other.subtype or "") != (node.subtype or "")
        ):
            continue
        score = cosine(vector, other_vector)
        if score < threshold:
            continue
        pair = {node.id, other_id}
        exists = session.query(KgResolutionCandidate).filter_by(reason="near_duplicate", status="open").all()
        if any({row.left_node_id, row.right_node_id} == pair for row in exists):
            continue
        session.add(
            KgResolutionCandidate(
                left_node_id=other_id,
                right_node_id=node.id,
                proposed_name=other.canonical_name,
                proposed_type=node.node_type,
                proposed_subtype=node.subtype or "",
                cosine=score,
                reason="near_duplicate",
                status="open",
            )
        )
        written += 1
    session.flush()
    return written


def embed_pending_nodes(session, *, limit: int, embed) -> int:
    nodes = (
        session.query(KgNode)
        .filter(KgNode.status == "active", KgNode.node_type != "event")
        .limit(limit)
        .all()
    )
    fresh: list[tuple[KgNode, list[float]]] = []
    for node in nodes:
        aliases = [row.alias for row in session.query(KgAlias).filter_by(node_id=node.id).all()]
        vectors = embed([embedding_text(node, aliases)])
        if not vectors:
            continue
        expected = int(load_knowledge_graph_config()["embedding"]["dimensions"])
        if len(vectors[0]) != expected:
            continue
        fresh.append((node, vectors[0]))
    if not fresh:
        return 0
    bind = session.get_bind()
    stored = _load_stored_vectors(session) if bind is not None and not is_sqlite_url(bind.url) else []
    for node, vector in fresh:
        neighbors = [(other.id, other_vector) for other, other_vector in fresh if other.id != node.id]
        neighbors.extend(stored)
        record_vector_candidates(session, node, vector, neighbors)
        _store_vector(session, node.id, vector)
    return len(fresh)


def _load_stored_vectors(session) -> list[tuple[str, list[float]]]:
    try:
        rows = session.execute(text("SELECT node_id, search_embedding FROM kg_node_embeddings")).all()
    except Exception:
        return []
    loaded = []
    for node_id, embedding in rows:
        if embedding is None:
            continue
        loaded.append((node_id, list(embedding)))
    return loaded


def _store_vector(session, node_id: str, vector: list[float]) -> None:
    bind = session.get_bind()
    if bind is None or is_sqlite_url(bind.url):
        return
    literal = "[" + ",".join(str(float(value)) for value in vector) + "]"
    session.execute(
        text(
            "INSERT INTO kg_node_embeddings (node_id, search_embedding, embedding_model, updated_at) "
            "VALUES (:node_id, CAST(:embedding AS vector), :model, CURRENT_TIMESTAMP) "
            "ON CONFLICT (node_id) DO UPDATE SET search_embedding = EXCLUDED.search_embedding, "
            "embedding_model = EXCLUDED.embedding_model, updated_at = CURRENT_TIMESTAMP"
        ),
        {
            "node_id": node_id,
            "embedding": literal,
            "model": load_knowledge_graph_config()["embedding"]["model"],
        },
    )


def ensure_kg_embedding_table(engine: Engine) -> None:
    if is_sqlite_url(engine.url):
        return
    dim = int(load_knowledge_graph_config()["embedding"]["dimensions"])
    try:
        with engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT (regexp_match(format_type(a.atttypid, a.atttypmod), 'vector\\((\\d+)\\)'))[1]::int
                    FROM pg_attribute a
                    JOIN pg_class c ON c.oid = a.attrelid
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = current_schema()
                      AND c.relname = 'kg_node_embeddings'
                      AND a.attname = 'search_embedding'
                      AND NOT a.attisdropped
                    """
                )
            ).fetchone()
            have = int(row[0]) if row and row[0] is not None else None
            if have == dim:
                return
            if have is not None:
                occupied = conn.execute(
                    text("SELECT COUNT(*) FROM kg_node_embeddings WHERE search_embedding IS NOT NULL")
                ).scalar()
                if occupied and int(occupied) > 0:
                    return
                conn.execute(text("DROP TABLE IF EXISTS kg_node_embeddings"))
            conn.execute(
                text(
                    "CREATE TABLE kg_node_embeddings ("
                    "node_id VARCHAR(32) PRIMARY KEY, "
                    f"search_embedding vector({dim}), "
                    "embedding_model VARCHAR(128), updated_at TIMESTAMP)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_kg_node_embeddings_hnsw "
                    "ON kg_node_embeddings USING hnsw (search_embedding vector_cosine_ops)"
                )
            )
    except Exception:
        return
