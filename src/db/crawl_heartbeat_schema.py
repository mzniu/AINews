"""Add crawl heartbeat columns on existing SQLite and PostgreSQL databases."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url

_TABLES = ("ingestion_jobs", "crawl_runs")


def ensure_crawl_heartbeat_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        if is_sqlite_url(engine.url):
            for table in _TABLES:
                rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
                names = {row[1] for row in rows}
                if names and "heartbeat_at" not in names:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN heartbeat_at DATETIME"))
            return
        for table in _TABLES:
            conn.execute(
                text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMP")
            )
