from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from src.db.engine import Base
from src.db.models.ingestion import IngestionSource
from src.utils.shadow_reads import shadow_read_scope


def test_shadow_read_failure_rolls_back_only_its_savepoint():
    engine = create_engine("sqlite:///:memory:")
    session = sessionmaker(bind=engine)()
    with pytest.raises(OperationalError):
        with shadow_read_scope(session) as enabled:
            assert enabled
            session.execute(text("SELECT * FROM missing_shadow_table"))

    assert session.is_active
    assert session.execute(text("SELECT 1")).scalar_one() == 1
    session.close()
    engine.dispose()


def test_shadow_read_scope_does_not_flush_pending_changes():
    engine = create_engine("sqlite:///:memory:")
    session = sessionmaker(bind=engine, autoflush=False)()
    session.add(
        IngestionSource(
            id="pending-shadow-source",
            slug="pending-shadow-source",
            display_name="Pending source",
            adapter_class="noop",
        )
    )
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        with shadow_read_scope(session) as enabled:
            assert not enabled
        assert len(session.new) == 1
        assert not statements
    finally:
        event.remove(engine, "before_cursor_execute", capture)
        session.rollback()
        session.close()
        engine.dispose()


def test_shadow_read_scope_rolls_back_candidate_only_orm_changes():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[IngestionSource.__table__])
    session = sessionmaker(bind=engine)()
    source = IngestionSource(
        id="shadow-source",
        slug="shadow-source",
        display_name="Original name",
        adapter_class="noop",
    )
    session.add(source)
    session.commit()

    with shadow_read_scope(session) as enabled:
        assert enabled
        source.display_name = "Candidate-only name"

    assert source.display_name == "Original name"
    assert not session.is_modified(source)
    session.close()
    engine.dispose()
