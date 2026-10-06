"""Fresh SQLite init produces ORM-complete schema (P1 gate)."""
from __future__ import annotations

from sqlalchemy import create_engine, text

from src.db.engine import init_db
from src.db.schema_parity import compare_schema_to_orm


def test_fresh_sqlite_init_matches_orm(tmp_path):
    db_path = tmp_path / "parity.db"
    url = f"sqlite:///{db_path.as_posix()}"
    init_db(url)
    engine = create_engine(url)
    try:
        assert compare_schema_to_orm(engine) == []
    finally:
        engine.dispose()


def test_compare_detects_missing_column_on_legacy_table(tmp_path):
    db_path = tmp_path / "legacy.db"
    url = f"sqlite:///{db_path.as_posix()}"
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE ingested_articles (
                    id VARCHAR(32) PRIMARY KEY,
                    source_id VARCHAR(64) NOT NULL,
                    canonical_url VARCHAR(1024) NOT NULL
                )
                """
            )
        )
    try:
        issues = compare_schema_to_orm(engine)
        assert any("ingested_articles" in item and "missing_column" in item for item in issues)
    finally:
        engine.dispose()
