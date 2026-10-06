"""Shared session commit helpers (SQLite lock retry)."""
from __future__ import annotations

from collections.abc import Generator
from typing import Callable

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from services.ingestion.db_retry import is_sqlite_locked, serialized_sqlite_write
from src.db.engine import get_session_factory, is_sqlite_url


def _session_uses_sqlite(session: Session) -> bool:
    bind = session.get_bind()
    if bind is None:
        return True
    return is_sqlite_url(bind.url)


def commit_session(session: Session) -> None:
    """Commit with serialized retry when backed by SQLite."""
    if _session_uses_sqlite(session):

        def _write() -> None:
            session.commit()

        serialized_sqlite_write(_write)
    else:
        session.commit()


def yield_db_session() -> Generator[Session, None, None]:
    """FastAPI dependency: yield session, commit on success, rollback on error."""
    session = get_session_factory()()
    try:
        yield session
        commit_session(session)
    except OperationalError as exc:
        session.rollback()
        if is_sqlite_locked(exc):
            raise RuntimeError("database busy, retry shortly") from exc
        raise
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_backend_label() -> str:
    """Safe label for health checks (no credentials)."""
    session = get_session_factory()()
    try:
        bind = session.get_bind()
        if bind is None:
            return "unknown"
        url = bind.url
        if is_sqlite_url(url):
            return "sqlite"
        return str(url.drivername or "unknown")
    finally:
        session.close()
