"""Database engine dialect branching (SQLite vs PostgreSQL)."""
from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from src.db.engine import build_connect_args, create_app_engine, is_sqlite_url


def test_is_sqlite_url_detects_sqlite():
    assert is_sqlite_url(make_url("sqlite:///tmp.db"))
    assert not is_sqlite_url(make_url("postgresql+psycopg://u:p@localhost/ainews"))


def test_sqlite_connect_args_include_thread_and_timeout():
    args = build_connect_args(make_url("sqlite:///data/ainews.db"))
    assert args == {"check_same_thread": False, "timeout": 60}


def test_postgres_connect_args_empty():
    args = build_connect_args(make_url("postgresql+psycopg://ainews:secret@127.0.0.1:5432/ainews"))
    assert args == {}


def test_sqlite_engine_enables_wal_on_connect(tmp_path):
    db_path = tmp_path / "wal_test.db"
    engine = create_app_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.connect() as conn:
        mode = conn.execute(text("PRAGMA journal_mode")).scalar()
    assert str(mode).lower() == "wal"


def test_postgres_engine_skips_sqlite_pragma_hook(tmp_path, monkeypatch):
    attached: list[object] = []

    def record_attach(engine: object) -> None:
        attached.append(engine)

    monkeypatch.setattr("src.db.engine._attach_sqlite_pragmas", record_attach)
    create_app_engine("postgresql+psycopg://ainews:secret@127.0.0.1:5432/ainews")
    assert attached == []

    db_path = tmp_path / "second.db"
    create_app_engine(f"sqlite:///{db_path.as_posix()}")
    assert len(attached) == 1
