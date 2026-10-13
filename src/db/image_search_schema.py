"""Migrations for image_relevance_evaluations search columns."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from loguru import logger

from src.db.engine import is_sqlite_url

_HNSW_INDEX_NAME = "ix_image_eval_embedding_hnsw"

_TEXT_COLUMNS: dict[str, str] = {
    "search_text": "TEXT",
    "embedding_model": "VARCHAR(64)",
    "embedded_at": "TIMESTAMP",
    "embedding_last_error": "TEXT",
}


def image_search_vector_column_exists(engine: Engine) -> bool:
    if is_sqlite_url(engine.url):
        return False
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'image_relevance_evaluations'
                  AND column_name = 'search_embedding'
                LIMIT 1
                """
            )
        ).fetchone()
        return row is not None


def configured_embedding_dimensions() -> int:
    from services.ingestion.image_search.config import load_image_search_config

    cfg = load_image_search_config().get("embedding") or {}
    return int(cfg.get("dimensions", 1536))


def search_embedding_column_dimensions(engine: Engine) -> int | None:
    if is_sqlite_url(engine.url):
        return None
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT (regexp_match(format_type(a.atttypid, a.atttypmod), 'vector\\((\\d+)\\)'))[1]::int AS dim
                FROM pg_attribute a
                JOIN pg_class c ON c.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = current_schema()
                  AND c.relname = 'image_relevance_evaluations'
                  AND a.attname = 'search_embedding'
                  AND NOT a.attisdropped
                """
            )
        ).fetchone()
    if not row or row[0] is None:
        return None
    return int(row[0])


def reconcile_search_embedding_dimension(engine: Engine) -> None:
    """Align vector(N) with config when safe (no embedded rows yet)."""
    if is_sqlite_url(engine.url):
        return
    want = configured_embedding_dimensions()
    have = search_embedding_column_dimensions(engine)
    if have == want:
        return
    with engine.connect() as conn:
        embedded = conn.execute(
            text(
                """
                SELECT COUNT(*) FROM image_relevance_evaluations
                WHERE search_embedding IS NOT NULL
                """
            )
        ).scalar()
    if embedded and int(embedded) > 0:
        logger.warning(
            "search_embedding dimension is {} but config wants {}; "
            "{} rows already embedded — skip auto migration",
            have,
            want,
            embedded,
        )
        return
    with engine.begin() as conn:
        conn.execute(text(f"DROP INDEX IF EXISTS {_HNSW_INDEX_NAME}"))
        if have is not None:
            conn.execute(
                text("ALTER TABLE image_relevance_evaluations DROP COLUMN search_embedding")
            )
        conn.execute(
            text(
                f"ALTER TABLE image_relevance_evaluations "
                f"ADD COLUMN search_embedding vector({want})"
            )
        )
    logger.info("search_embedding column set to vector({})", want)


def ensure_image_search_columns(engine: Engine) -> None:
    if is_sqlite_url(engine.url):
        _ensure_sqlite_image_search_columns(engine)
        return
    _ensure_postgres_image_search_columns(engine)
    reconcile_search_embedding_dimension(engine)


def _ensure_sqlite_image_search_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(image_relevance_evaluations)")).fetchall()
        columns = {row[1] for row in rows}
        if not columns:
            return
        for name, col_type in _TEXT_COLUMNS.items():
            if name not in columns:
                conn.execute(
                    text(f"ALTER TABLE image_relevance_evaluations ADD COLUMN {name} {col_type}")
                )


def _ensure_postgres_image_search_columns(engine: Engine) -> None:
    from src.db.postgres_extensions import ensure_pgvector

    with engine.begin() as conn:
        for name, col_type in _TEXT_COLUMNS.items():
            conn.execute(
                text(
                    f"ALTER TABLE image_relevance_evaluations "
                    f"ADD COLUMN IF NOT EXISTS {name} {col_type}"
                )
            )

    if not ensure_pgvector(engine):
        return

    if image_search_vector_column_exists(engine):
        return

    dim = configured_embedding_dimensions()
    with engine.begin() as conn:
        conn.execute(
            text(
                f"ALTER TABLE image_relevance_evaluations "
                f"ADD COLUMN search_embedding vector({dim})"
            )
        )
