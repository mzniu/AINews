"""Add article image hash columns on existing SQLite and PostgreSQL databases."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url

HASH_COLUMNS = {
    "content_sha256": "VARCHAR(64)",
    "image_dhash": "VARCHAR(16)",
    "linked_image_id": "VARCHAR(32)",
}
INDEX_SQL = (
    "CREATE INDEX IF NOT EXISTS ix_article_images_content_sha256 "
    "ON article_images (content_sha256)"
)


def postgres_hash_ddl() -> list[str]:
    alters = [
        f"ALTER TABLE article_images ADD COLUMN IF NOT EXISTS {name} {col_type}"
        for name, col_type in HASH_COLUMNS.items()
    ]
    return [*alters, INDEX_SQL]


def ensure_article_image_hash_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        if is_sqlite_url(engine.url):
            rows = conn.execute(text("PRAGMA table_info(article_images)")).fetchall()
            names = {row[1] for row in rows}
            if not names:
                return
            for name, col_type in HASH_COLUMNS.items():
                if name not in names:
                    conn.execute(text(f"ALTER TABLE article_images ADD COLUMN {name} {col_type}"))
        else:
            for statement in postgres_hash_ddl():
                if statement == INDEX_SQL:
                    break
                conn.execute(text(statement))
        conn.execute(text(INDEX_SQL))
