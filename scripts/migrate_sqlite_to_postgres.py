#!/usr/bin/env python
"""Copy SQLite ingestion DB into PostgreSQL (ORM tables, batched inserts)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import MetaData, Table, inspect, insert, select, text
from sqlalchemy.engine import Engine

# Repo root on sys.path when run as script
_REPO = Path(__file__).resolve().parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.db.engine import Base, create_app_engine, init_db, is_sqlite_url  # noqa: E402
from src.db.schema_parity import assert_schema_parity, compare_schema_to_orm, register_orm_models  # noqa: E402

_BATCH = 1500


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.resolve().as_posix()}"


def _reset_public_schema(pg: Engine) -> None:
    with pg.connect() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
        conn.execute(text("GRANT ALL ON SCHEMA public TO public"))
        conn.commit()


def _reset_sequences(pg: Engine) -> None:
    insp = inspect(pg)
    with pg.connect() as conn:
        for table_name in insp.get_table_names():
            pk_cols = insp.get_pk_constraint(table_name).get("constrained_columns") or []
            if len(pk_cols) != 1:
                continue
            col = pk_cols[0]
            col_info = next(c for c in insp.get_columns(table_name) if c["name"] == col)
            if col_info.get("autoincrement") is not True and "nextval" not in str(
                col_info.get("default") or ""
            ):
                continue
            seq = conn.execute(
                text("SELECT pg_get_serial_sequence(:tbl, :col)"),
                {"tbl": table_name, "col": col},
            ).scalar()
            if not seq:
                continue
            conn.execute(
                text(
                    f"SELECT setval(:seq, COALESCE((SELECT MAX({col}) FROM {table_name}), 1), true)"
                ),
                {"seq": seq},
            )
        conn.commit()


def _reflect_sqlite_table(sqlite: Engine, name: str) -> Table | None:
    meta = MetaData()
    try:
        return Table(name, meta, autoload_with=sqlite)
    except Exception:
        return None


def _copy_table(sqlite: Engine, pg: Engine, orm_table: Table, sqlite_table: Table) -> int:
    orm_cols = {c.name for c in orm_table.columns}
    cols = [c for c in sqlite_table.columns if c.name in orm_cols]
    if not cols:
        return 0
    col_names = [c.name for c in cols]
    src = select(*(sqlite_table.c[n] for n in col_names))
    total = 0
    with sqlite.connect() as src_conn, pg.connect() as dst_conn:
        stream = src_conn.execution_options(stream_results=True).execute(src)
        batch: list[dict] = []
        while True:
            rows = stream.fetchmany(_BATCH)
            if not rows:
                break
            for row in rows:
                batch.append({k: row._mapping[k] for k in col_names})
            if batch:
                dst_conn.execute(insert(orm_table), batch)
                total += len(batch)
                batch.clear()
        dst_conn.commit()
    return total


def migrate(sqlite_path: Path, postgres_url: str, *, dry_run: bool = False) -> int:
    if not sqlite_path.is_file():
        raise SystemExit(f"SQLite database not found: {sqlite_path}")
    if is_sqlite_url(postgres_url):
        raise SystemExit("Target must be a PostgreSQL URL")

    register_orm_models()
    sqlite_url = _sqlite_url(sqlite_path)
    if dry_run:
        print(f"Would migrate {sqlite_url} -> {postgres_url.split('@')[-1]}")
        print(f"ORM tables: {len(Base.metadata.sorted_tables)}")
        return 0

    sqlite_engine = create_app_engine(sqlite_url)
    sqlite_names = set(inspect(sqlite_engine).get_table_names())

    print(f"==> Resetting PostgreSQL schema ({postgres_url.split('@')[-1]}) ...")
    pg_engine = create_app_engine(postgres_url)
    _reset_public_schema(pg_engine)
    pg_engine.dispose()

    print("==> Creating tables from ORM ...")
    init_db(postgres_url)
    pg_engine = create_app_engine(postgres_url)

    print("==> Copying rows ...")
    copied: list[tuple[str, int]] = []
    for orm_table in Base.metadata.sorted_tables:
        if orm_table.name not in sqlite_names:
            print(f"  skip {orm_table.name} (not in SQLite)")
            continue
        sqlite_table = _reflect_sqlite_table(sqlite_engine, orm_table.name)
        if sqlite_table is None:
            print(f"  skip {orm_table.name} (reflect failed)")
            continue
        n = _copy_table(sqlite_engine, pg_engine, orm_table, sqlite_table)
        copied.append((orm_table.name, n))
        if n:
            print(f"  {orm_table.name}: {n}")

    print("==> Resetting sequences ...")
    _reset_sequences(pg_engine)

    issues = compare_schema_to_orm(pg_engine)
    if issues:
        for line in issues:
            print(line)
        pg_engine.dispose()
        sqlite_engine.dispose()
        return 1
    assert_schema_parity(pg_engine)
    pg_engine.dispose()
    sqlite_engine.dispose()

    total_rows = sum(n for _, n in copied)
    print(f"==> Migration complete ({total_rows} rows across {len(copied)} tables).")
    print("    Media paths under AINEWS_DATA_DIR are unchanged; keep ainews.db as backup.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate SQLite ainews.db to PostgreSQL.")
    parser.add_argument("--sqlite-path", type=Path, required=True)
    parser.add_argument(
        "--postgres-url",
        default=os.getenv("INGESTION_DATABASE_URL", ""),
        help="postgresql+psycopg://... (default: INGESTION_DATABASE_URL)",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    url = (args.postgres_url or "").strip()
    if not url and not args.dry_run:
        raise SystemExit("Set --postgres-url or INGESTION_DATABASE_URL")
    return migrate(args.sqlite_path, url, dry_run=args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
