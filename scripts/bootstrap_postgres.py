#!/usr/bin/env python
"""Initialize PostgreSQL schema and verify ORM parity (P2 bootstrap)."""
from __future__ import annotations

import argparse
import os
import sys

from src.db.engine import create_app_engine, init_db, is_sqlite_url
from src.db.schema_parity import assert_schema_parity, compare_schema_to_orm


def _resolve_url(explicit: str | None) -> str:
    url = (explicit or os.getenv("INGESTION_DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("Set INGESTION_DATABASE_URL or pass --database-url")
    if is_sqlite_url(url):
        raise SystemExit("bootstrap_postgres expects a postgresql:// or postgresql+psycopg:// URL")
    return url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create tables on PostgreSQL and verify schema parity.")
    parser.add_argument("--database-url", default="", help="Overrides INGESTION_DATABASE_URL")
    parser.add_argument("--check-only", action="store_true", help="Skip init_db; only compare schema")
    args = parser.parse_args(argv)

    url = _resolve_url(args.database_url or None)
    if not args.check_only:
        print(f"Initializing schema on {url.split('@')[-1]} ...")
        init_db(url)

    engine = create_app_engine(url)
    try:
        issues = compare_schema_to_orm(engine)
        if issues:
            for line in issues:
                print(line)
            return 1
        assert_schema_parity(engine)
    finally:
        engine.dispose()

    print("Schema parity OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
