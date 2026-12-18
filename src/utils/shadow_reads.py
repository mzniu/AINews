"""Helpers for side-effect-free shadow reads in an existing session."""
from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Iterator

from sqlalchemy.orm import Session


@contextmanager
def shadow_read_scope(session: Session) -> Iterator[bool]:
    """Run optional read comparisons inside a savepoint when the session is clean.

    A nested transaction would flush pending objects before it starts, which can
    change the behavior of callers that deliberately use ``autoflush=False``.
    Skip the comparison in that case. Roll back the candidate savepoint on both
    success and failure so the comparison cannot persist state or poison the
    caller's transaction.
    """
    if session.new or session.dirty or session.deleted:
        yield False
        return

    nested = session.begin_nested()
    try:
        yield True
    except BaseException:
        if nested.is_active:
            nested.rollback()
        raise
    else:
        if nested.is_active:
            nested.rollback()
