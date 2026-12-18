"""Database indexes for the high-volume article list read paths.

The indexes live outside ORM metadata so a legacy database can add missing
columns before an index references them. SQLite creates indexes idempotently
during initialization. PostgreSQL uses a separate concurrent migration.
"""
from __future__ import annotations

from loguru import logger
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


_SQLITE_INDEXES = (
    (
        "ix_article_images_article_sort",
        "CREATE INDEX IF NOT EXISTS ix_article_images_article_sort "
        "ON article_images (article_id, sort_order)",
        "article_images",
        {"article_id", "sort_order"},
    ),
    (
        "ix_ingested_articles_industry_published_id",
        "CREATE INDEX IF NOT EXISTS ix_ingested_articles_industry_published_id "
        "ON ingested_articles (industry_id, published_at DESC, id ASC)",
        "ingested_articles",
        {"industry_id", "published_at", "id"},
    ),
    (
        "ix_ingested_articles_industry_score_published_id",
        "CREATE INDEX IF NOT EXISTS ix_ingested_articles_industry_score_published_id "
        "ON ingested_articles (industry_id, score_total DESC, published_at DESC, id ASC)",
        "ingested_articles",
        {"industry_id", "score_total", "published_at", "id"},
    ),
    (
        "ix_ingested_articles_industry_editorial_published_id",
        "CREATE INDEX IF NOT EXISTS ix_ingested_articles_industry_editorial_published_id "
        "ON ingested_articles "
        "(industry_id, editorial_score_total DESC, published_at DESC, id ASC)",
        "ingested_articles",
        {"industry_id", "editorial_score_total", "published_at", "id"},
    ),
)

_POSTGRES_INDEXES = (
    (
        "ix_article_images_article_sort",
        "article_images",
        ("article_id", "sort_order"),
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_article_images_article_sort "
        "ON article_images (article_id, sort_order)",
    ),
    (
        "ix_ingested_articles_industry_published_id",
        "ingested_articles",
        ("industry_id", "published_at DESC NULLS LAST", "id"),
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ingested_articles_industry_published_id "
        "ON ingested_articles (industry_id, published_at DESC NULLS LAST, id ASC)",
    ),
    (
        "ix_ingested_articles_industry_score_published_id",
        "ingested_articles",
        ("industry_id", "score_total DESC NULLS LAST", "published_at DESC NULLS LAST", "id"),
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ingested_articles_industry_score_published_id "
        "ON ingested_articles "
        "(industry_id, score_total DESC NULLS LAST, published_at DESC NULLS LAST, id ASC)",
    ),
    (
        "ix_ingested_articles_industry_editorial_published_id",
        "ingested_articles",
        ("industry_id", "editorial_score_total DESC NULLS LAST", "published_at DESC NULLS LAST", "id"),
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ingested_articles_industry_editorial_published_id "
        "ON ingested_articles "
        "(industry_id, editorial_score_total DESC NULLS LAST, published_at DESC NULLS LAST, id ASC)",
    ),
)


def ensure_sqlite_performance_indexes(engine: Engine) -> list[str]:
    """Create available SQLite indexes after the column migration has run."""
    if engine.dialect.name != "sqlite":
        return []

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    created_or_present: list[str] = []
    with engine.begin() as connection:
        for name, ddl, table, required_columns in _SQLITE_INDEXES:
            if table not in tables:
                logger.warning("performance index skipped because table is missing name={}", name)
                continue
            columns = {item["name"] for item in inspector.get_columns(table)}
            missing = required_columns - columns
            if missing:
                logger.warning(
                    "performance index skipped because columns are missing name={} columns={}",
                    name,
                    ",".join(sorted(missing)),
                )
                continue
            connection.exec_driver_sql(ddl)
            created_or_present.append(name)
    return created_or_present


def ensure_postgres_performance_indexes(engine: Engine) -> list[str]:
    """Build PostgreSQL indexes concurrently, outside a transaction block."""
    if engine.dialect.name != "postgresql":
        return []

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        original_lock_timeout, original_statement_timeout = connection.execute(
            text(
                "SELECT current_setting('lock_timeout'), "
                "current_setting('statement_timeout')"
            )
        ).one()

        def reset_timeouts() -> None:
            try:
                connection.execute(
                    text("SELECT set_config('statement_timeout', :timeout, false)"),
                    {"timeout": original_statement_timeout},
                )
                connection.execute(
                    text("SELECT set_config('lock_timeout', :timeout, false)"),
                    {"timeout": original_lock_timeout},
                )
            except Exception:
                connection.invalidate()
                raise

        try:
            connection.exec_driver_sql("SET lock_timeout = '5s'")
            connection.exec_driver_sql("SET statement_timeout = '10min'")
            for name, table_name, expected_keys, ddl in _POSTGRES_INDEXES:
                state = connection.execute(
                    text(
                        "SELECT target.oid AS table_oid, table_ns.nspname AS table_schema, "
                        "idx.oid AS index_oid, idx.relkind AS index_relkind, "
                        "index_meta.indrelid AS index_table_oid, index_meta.indisvalid, "
                        "index_meta.indisunique, index_meta.indpred IS NULL AS unpartial, "
                        "index_meta.indnatts, index_meta.indnkeyatts, access_method.amname, "
                        "pg_get_indexdef(idx.oid) AS index_definition "
                        "FROM (SELECT to_regclass(:table_name) AS oid) resolved "
                        "LEFT JOIN pg_class target ON target.oid = resolved.oid "
                        "LEFT JOIN pg_namespace table_ns ON table_ns.oid = target.relnamespace "
                        "LEFT JOIN pg_class idx ON idx.relnamespace = target.relnamespace "
                        "AND idx.relname = :index_name "
                        "LEFT JOIN pg_index index_meta ON index_meta.indexrelid = idx.oid "
                        "LEFT JOIN pg_am access_method ON access_method.oid = idx.relam"
                    ),
                    {"table_name": table_name, "index_name": name},
                ).mappings().one()

                table_oid = state["table_oid"]
                if table_oid is None:
                    raise RuntimeError(
                        f"Cannot create performance index {name}: table {table_name} is missing"
                    )

                if state["index_oid"] is not None:
                    index_is_ours = (
                        state["index_relkind"] == "i"
                        and state["index_table_oid"] == table_oid
                    )
                    if not index_is_ours:
                        raise RuntimeError(
                            f"Cannot create performance index {name}: same-name relation "
                            f"in schema {state['table_schema']} is not an index on {table_name}"
                        )

                    def canonical_identifier(identifier: str) -> str:
                        return connection.dialect.identifier_preparer.quote(identifier)

                    qualified_table = (
                        f"{canonical_identifier(state['table_schema'])}."
                        f"{canonical_identifier(table_name)}"
                    )
                    expected_definition = (
                        f"CREATE INDEX {canonical_identifier(name)} "
                        f"ON {qualified_table} USING btree ({', '.join(expected_keys)})"
                    )
                    definition_matches = (
                        state["index_definition"] == expected_definition
                        and not state["indisunique"]
                        and state["unpartial"]
                        and state["indnatts"] == len(expected_keys)
                        and state["indnkeyatts"] == len(expected_keys)
                        and state["amname"] == "btree"
                    )
                    if not definition_matches:
                        raise RuntimeError(
                            f"Cannot create performance index {name}: existing index definition "
                            f"differs; definition={state['index_definition']!r}, "
                            f"expected={expected_definition!r}, "
                            f"unique={state['indisunique']!r}, partial={not state['unpartial']!r}, "
                            f"access_method={state['amname']!r}"
                        )

                    if not state["indisvalid"]:
                        raise RuntimeError(
                            f"Cannot create performance index {name}: existing index is invalid; "
                            "inspect it and remove it concurrently before rerunning the migration"
                        )

                connection.exec_driver_sql(ddl)
            connection.exec_driver_sql("ANALYZE ingested_articles")
            connection.exec_driver_sql("ANALYZE article_images")
        except BaseException:
            try:
                reset_timeouts()
            except Exception:
                logger.exception("failed to reset PostgreSQL performance migration timeouts")
                connection.invalidate()
            raise
        reset_timeouts()
    return [name for name, _table, _keys, _ddl in _POSTGRES_INDEXES]


def main() -> None:
    """Run the PostgreSQL concurrent index migration explicitly."""
    from src.db.engine import create_app_engine

    engine = create_app_engine()
    try:
        names = ensure_postgres_performance_indexes(engine)
        if not names:
            raise SystemExit("The configured database is not PostgreSQL")
        logger.info("performance indexes ready count={}", len(names))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
