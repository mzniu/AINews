#!/usr/bin/env python
"""CLI wrapper for schema parity (P1 gate)."""
from __future__ import annotations

import argparse
import os
import sys

from src.db.engine import create_app_engine, is_sqlite_url
from src.db.schema_parity import compare_schema_to_orm


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare database schema to SQLAlchemy ORM metadata.")
    parser.add_argument(
        "--database-url",
        default=os.getenv("INGESTION_DATABASE_URL", ""),
        help="Database URL (default: INGESTION_DATABASE_URL)",
    )
    args = parser.parse_args(argv)
    url = (args.database_url or "").strip()
    if not url:
        raise SystemExit("Pass --database-url or set INGESTION_DATABASE_URL")

    engine = create_app_engine(url)
    try:
        issues = compare_schema_to_orm(engine)
    finally:
        engine.dispose()

    dialect = "sqlite" if is_sqlite_url(url) else "postgresql"
    if issues:
        print(f"Schema parity FAILED ({dialect}):")
        for line in issues:
            print(f"  - {line}")
        return 1

    print(f"Schema parity OK ({dialect}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
