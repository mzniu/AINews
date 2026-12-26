"""Fresh SQLite init produces ORM-complete schema (P1 gate)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from src.db.engine import _ensure_sqlite_columns, init_db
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


def test_existing_sqlite_gains_nullable_editorial_score_without_changing_old_rows(tmp_path):
    url = f"sqlite:///{(tmp_path / 'upgrade.db').as_posix()}"
    init_db(url)
    with create_engine(url).begin() as conn:
        conn.execute(text(
            "DROP INDEX ix_ingested_articles_industry_editorial_published_id"
        ))
        conn.execute(text("ALTER TABLE ingested_articles DROP COLUMN editorial_score_total"))
        conn.execute(text(
            "INSERT INTO ingested_articles (id, title, source_id, canonical_url, keywords_json, "
            "tags_json, status, created_at, playbook_force_current, industry_id) "
            "VALUES ('old', '旧新闻', 'src', 'https://example.com', '[]', '[]', 'fetched', "
            "CURRENT_TIMESTAMP, FALSE, 'tech/ai')"
        ))

    engine = create_engine(url)
    try:
        for _ in range(2):
            _ensure_sqlite_columns(engine)
        column = next(column for column in inspect(engine).get_columns("ingested_articles")
                      if column["name"] == "editorial_score_total")
        assert column["nullable"]
        with engine.connect() as conn:
            assert conn.execute(text(
                "SELECT editorial_score_total FROM ingested_articles WHERE id='old'"
            )).one() == (None,)
    finally:
        engine.dispose()


def test_snapshot_upgrade_preserves_unidentified_historical_records(tmp_path):
    url = f"sqlite:///{(tmp_path / 'post-id.db').as_posix()}"
    init_db(url)
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            if "platform_post_id" in {c["name"] for c in inspect(conn).get_columns("publish_post_metric_snapshots")}:
                conn.execute(text("ALTER TABLE publish_post_metric_snapshots DROP COLUMN platform_post_id"))
            conn.execute(text(
                "INSERT INTO publish_post_metric_snapshots"
                " (id, job_id, account_id, platform, snapshot_date, fetched_at, view_count)"
                " VALUES ('old', 'job', 'acc', 'douyin', '2025-01-01', CURRENT_TIMESTAMP, 42)"
            ))
        _ensure_sqlite_columns(engine)
        _ensure_sqlite_columns(engine)
        with engine.connect() as conn:
            assert conn.execute(text(
                "SELECT view_count, platform_post_id FROM publish_post_metric_snapshots WHERE id='old'"
            )).one() == (42, None)
        assert compare_schema_to_orm(engine) == []
    finally:
        engine.dispose()


def test_sqlite_performance_indexes_are_created_idempotently(tmp_path):
    from src.db.performance_indexes import ensure_sqlite_performance_indexes

    url = f"sqlite:///{(tmp_path / 'indexes.db').as_posix()}"
    init_db(url)
    engine = create_engine(url)
    try:
        expected = {
            "ix_article_images_article_sort",
            "ix_ingested_articles_industry_published_id",
            "ix_ingested_articles_industry_score_published_id",
            "ix_ingested_articles_industry_editorial_published_id",
        }
        assert expected <= {
            index["name"]
            for table in ("article_images", "ingested_articles")
            for index in inspect(engine).get_indexes(table)
        }
        assert set(ensure_sqlite_performance_indexes(engine)) == expected
    finally:
        engine.dispose()


def test_sqlite_index_failure_does_not_block_database_initialization(
    tmp_path, monkeypatch
):
    from src.db.engine import get_engine

    def fail_index_creation(_engine):
        raise OSError("index storage unavailable")

    monkeypatch.setattr(
        "src.db.performance_indexes.ensure_sqlite_performance_indexes",
        fail_index_creation,
    )
    url = f"sqlite:///{(tmp_path / 'indexes-fail.db').as_posix()}"
    try:
        init_db(url)
        assert "ingested_articles" in inspect(get_engine()).get_table_names()
    finally:
        get_engine().dispose()


def test_postgres_index_migration_uses_bounded_concurrent_ddl():
    from types import SimpleNamespace

    from src.db.performance_indexes import (
        _POSTGRES_INDEXES,
        ensure_postgres_performance_indexes,
    )

    statements = []
    checks = []
    restorations = []
    invalid_name = "ix_ingested_articles_industry_score_published_id"
    index_valid = True
    index_present = True
    wrong_owner = False
    wrong_definition = False

    class Result:
        def __init__(self, value):
            self.value = value

        def mappings(self):
            return self

        def one(self):
            return self.value

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execution_options(self, **kwargs):
            assert kwargs == {"isolation_level": "AUTOCOMMIT"}
            return self

        def execute(self, statement, params=None):
            sql = str(statement)
            if "current_setting(" in sql:
                return Result(("2s", "15s"))
            if "set_config(" in sql:
                setting = sql.split("'")[1]
                restorations.append((setting, params["timeout"]))
                return Result(None)

            checks.append(params["index_name"])
            spec = next(item for item in _POSTGRES_INDEXES if item[0] == params["index_name"])
            table_oid = 100 if params["table_name"] == "article_images" else 200
            has_index = index_present and params["index_name"] == invalid_name
            actual_keys = ("unrelated_column",) if wrong_definition and has_index else spec[2]
            return Result(
                {
                    "table_oid": table_oid,
                    "table_schema": "public",
                    "index_oid": 300 if has_index else None,
                    "index_relkind": "i" if has_index else None,
                    "index_table_oid": table_oid + 1 if has_index and wrong_owner else table_oid if has_index else None,
                    "indisvalid": index_valid if has_index else None,
                    "indisunique": False if has_index else None,
                    "unpartial": True if has_index else None,
                    "indnatts": len(spec[2]) if has_index else None,
                    "indnkeyatts": len(spec[2]) if has_index else None,
                    "amname": "btree" if has_index else None,
                    "index_definition": (
                        f"CREATE INDEX {params['index_name']} ON public.{params['table_name']} "
                        f"USING btree ({', '.join(actual_keys)})"
                        if has_index
                        else None
                    ),
                }
            )

        def invalidate(self):
            raise AssertionError("unexpected connection invalidation")

        def exec_driver_sql(self, statement):
            statements.append(statement)

    connection = Connection()
    connection.dialect = SimpleNamespace(
        identifier_preparer=SimpleNamespace(quote=lambda value: value)
    )
    fake_engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        connect=lambda: connection,
    )

    created = ensure_postgres_performance_indexes(fake_engine)

    assert created == [name for name, _table, _keys, _ddl in _POSTGRES_INDEXES]
    assert checks == created
    assert "SET lock_timeout = '5s'" in statements
    assert "SET statement_timeout = '10min'" in statements
    assert not any(statement.startswith("DROP INDEX") for statement in statements)
    assert sum(statement.startswith("CREATE INDEX CONCURRENTLY") for statement in statements) == 4
    assert statements[-2:] == [
        "ANALYZE ingested_articles",
        "ANALYZE article_images",
    ]
    assert restorations == [
        ("statement_timeout", "15s"),
        ("lock_timeout", "2s"),
    ]

    index_valid = False
    statements.clear()
    checks.clear()
    restorations.clear()
    with pytest.raises(RuntimeError, match="existing index is invalid"):
        ensure_postgres_performance_indexes(fake_engine)
    assert not any(statement.startswith("DROP INDEX") for statement in statements)
    assert restorations == [
        ("statement_timeout", "15s"),
        ("lock_timeout", "2s"),
    ]

    wrong_owner = True
    statements.clear()
    restorations.clear()
    with pytest.raises(RuntimeError, match="not an index on ingested_articles"):
        ensure_postgres_performance_indexes(fake_engine)
    assert not any(statement.startswith("DROP INDEX") for statement in statements)
    assert restorations == [
        ("statement_timeout", "15s"),
        ("lock_timeout", "2s"),
    ]

    wrong_owner = False
    index_valid = True
    wrong_definition = True
    statements.clear()
    restorations.clear()
    with pytest.raises(RuntimeError, match="existing index definition differs"):
        ensure_postgres_performance_indexes(fake_engine)
    assert not any(statement.startswith("DROP INDEX") for statement in statements)
    assert restorations == [
        ("statement_timeout", "15s"),
        ("lock_timeout", "2s"),
    ]
