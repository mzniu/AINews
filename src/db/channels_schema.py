"""Add WeChat Channels columns on existing databases."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url


def ensure_channels_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        if is_sqlite_url(engine.url):
            presenter = conn.execute(text("PRAGMA table_info(presenter_profiles)")).fetchall()
            presenter_names = {row[1] for row in presenter}
            if presenter_names and "likeness_authorized" not in presenter_names:
                conn.execute(
                    text(
                        "ALTER TABLE presenter_profiles ADD COLUMN likeness_authorized BOOLEAN DEFAULT 0"
                    )
                )
            accounts = conn.execute(text("PRAGMA table_info(publisher_accounts)")).fetchall()
            account_names = {row[1] for row in accounts}
            if account_names and "series_json" not in account_names:
                conn.execute(
                    text("ALTER TABLE publisher_accounts ADD COLUMN series_json TEXT DEFAULT '{}'")
                )
            return
        conn.execute(
            text(
                "ALTER TABLE presenter_profiles "
                "ADD COLUMN IF NOT EXISTS likeness_authorized BOOLEAN DEFAULT FALSE"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE publisher_accounts "
                "ADD COLUMN IF NOT EXISTS series_json TEXT DEFAULT '{}'"
            )
        )