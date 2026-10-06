"""Optional smoke: init_db against PostgreSQL when INGESTION_DATABASE_URL is set."""
from __future__ import annotations

import os

import pytest

from src.db.engine import create_app_engine, init_db, is_sqlite_url
from src.db.schema_parity import assert_schema_parity


@pytest.mark.skipif(
    not os.getenv("INGESTION_DATABASE_URL", "").startswith("postgresql"),
    reason="Set INGESTION_DATABASE_URL=postgresql+psycopg://... to run",
)
def test_init_db_on_postgres():
    url = os.environ["INGESTION_DATABASE_URL"]
    assert not is_sqlite_url(url)
    init_db(url)
    engine = create_app_engine(url)
    try:
        assert_schema_parity(engine)
        with engine.connect() as conn:
            row = conn.exec_driver_sql(
                "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = 'public' LIMIT 1"
            ).first()
            assert row is not None
    finally:
        engine.dispose()
