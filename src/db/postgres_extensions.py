"""PostgreSQL extension helpers (desktop embedded PG)."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url


def pgvector_installed(engine: Engine) -> bool:
    if is_sqlite_url(engine.url):
        return False
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT 1 FROM pg_extension WHERE extname = 'vector' LIMIT 1"
            )
        ).fetchone()
        return row is not None


def pgvector_version(engine: Engine) -> str | None:
    if is_sqlite_url(engine.url):
        return None
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector' LIMIT 1")
        ).fetchone()
        return str(row[0]) if row else None


def ensure_pgvector(engine: Engine) -> bool:
    """Create pgvector extension; return True if available after call."""
    if is_sqlite_url(engine.url):
        return False
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    except Exception:
        return False
    return pgvector_installed(engine)
