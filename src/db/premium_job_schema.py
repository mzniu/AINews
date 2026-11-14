"""Add mode and updated_at on premium jobs that already exist."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url


def ensure_premium_job_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        if is_sqlite_url(engine.url):
            rows = conn.execute(text("PRAGMA table_info(premium_video_jobs)")).fetchall()
            names = {row[1] for row in rows}
            if not names:
                return
            if "mode" not in names:
                conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN mode VARCHAR(16) DEFAULT 'execute'"))
            if "updated_at" not in names:
                conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN updated_at DATETIME"))
            return
        conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN IF NOT EXISTS mode VARCHAR(16) DEFAULT 'execute'"))
        conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP"))
