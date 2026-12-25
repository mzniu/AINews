"""Small forward-compatible migrations for Channel Radar tables."""
from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def ensure_channel_radar_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    if "channel_radar_observations" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("channel_radar_observations")}
    if "source_refs_json" in columns:
        return
    with engine.begin() as connection:
        # The table/column names are fixed constants. TEXT and this DEFAULT are
        # supported by SQLite and PostgreSQL, the two database backends used here.
        connection.execute(text(
            "ALTER TABLE channel_radar_observations "
            "ADD COLUMN source_refs_json TEXT NOT NULL DEFAULT '{}'"
        ))
