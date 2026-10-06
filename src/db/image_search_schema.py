"""Migrations for image_relevance_evaluations search columns."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url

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


def ensure_image_search_columns(engine: Engine) -> None:
    if is_sqlite_url(engine.url):
        _ensure_sqlite_image_search_columns(engine)
        return
    _ensure_postgres_image_search_columns(engine)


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

    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE image_relevance_evaluations "
                "ADD COLUMN search_embedding vector(1536)"
            )
        )
