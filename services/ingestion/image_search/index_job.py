"""HNSW index lifecycle for search_embedding (PostgreSQL only)."""
from __future__ import annotations

from loguru import logger
from sqlalchemy import text
from sqlalchemy.engine import Engine

from services.ingestion.image_search.config import load_image_search_config
from services.ingestion.image_search.stats import image_embedding_stats
from src.db.engine import get_session_factory, is_sqlite_url

_INDEX_NAME = "ix_image_eval_embedding_hnsw"


def _index_exists(engine: Engine) -> bool:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT 1 FROM pg_indexes
                WHERE schemaname = current_schema()
                  AND indexname = :name
                LIMIT 1
                """
            ),
            {"name": _INDEX_NAME},
        ).fetchone()
        return row is not None


def embedding_coverage_ratio(engine: Engine) -> float:
    session = get_session_factory()()
    try:
        stats = image_embedding_stats(session)
        eligible = stats.get("eligible", 0)
        embedded = stats.get("embedded", 0)
        if eligible <= 0:
            return 1.0
        return float(embedded) / float(eligible)
    finally:
        session.close()


def ensure_hnsw_index(engine: Engine, *, force: bool = False) -> str:
    """
    Create HNSW index when coverage threshold met.
    Returns: exists | created | skipped_sqlite | skipped_capability | skipped_ratio | failed
    """
    if is_sqlite_url(engine.url):
        return "skipped_sqlite"

    from services.ingestion.image_search.capability import get_image_search_capability

    if get_image_search_capability() != "pgvector":
        return "skipped_capability"

    if _index_exists(engine):
        return "exists"

    cfg = load_image_search_config().get("search") or {}
    min_ratio = float(cfg.get("index_min_embedded_ratio", 0.8))
    ratio = embedding_coverage_ratio(engine)
    if not force and ratio < min_ratio:
        logger.info(
            "HNSW index deferred: embedded ratio {:.1%} < {:.0%}",
            ratio,
            min_ratio,
        )
        return "skipped_ratio"

    ddl = f"""
        CREATE INDEX CONCURRENTLY IF NOT EXISTS {_INDEX_NAME}
        ON image_relevance_evaluations
        USING hnsw (search_embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
    """
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text(ddl))
    except Exception as exc:
        logger.warning("HNSW index create failed: {}", exc)
        return "failed"

    return "created"


def hnsw_index_status(engine: Engine) -> dict[str, object]:
    if is_sqlite_url(engine.url):
        return {"present": False, "reason": "sqlite"}
    return {
        "present": _index_exists(engine),
        "coverage_ratio": embedding_coverage_ratio(engine),
    }
