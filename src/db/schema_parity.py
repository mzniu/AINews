"""Compare live database columns to SQLAlchemy ORM metadata."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from src.db.engine import Base


def register_orm_models() -> None:
    import src.db.models.ingestion  # noqa: F401
    import src.db.models.publishing  # noqa: F401
    import src.db.models.publishing_metrics  # noqa: F401
    import src.db.models.llm_usage  # noqa: F401
    import src.db.models.playbook  # noqa: F401
    import src.db.models.knowledge_graph  # noqa: F401
    import src.db.models.premium_video  # noqa: F401
    import src.db.models.media_agent  # noqa: F401
    import src.db.models.channel_radar  # noqa: F401


@dataclass(frozen=True)
class SchemaIssue:
    kind: str
    table: str
    detail: str

    def __str__(self) -> str:
        return f"{self.kind}: {self.table} — {self.detail}"


def expected_orm_columns() -> dict[str, set[str]]:
    register_orm_models()
    expected: dict[str, set[str]] = {}
    for table in Base.metadata.sorted_tables:
        expected[table.name] = {column.name for column in table.columns}
    return expected


def actual_db_columns(engine: Engine) -> dict[str, set[str]]:
    inspector = inspect(engine)
    actual: dict[str, set[str]] = {}
    for name in inspector.get_table_names():
        actual[name] = {column["name"] for column in inspector.get_columns(name)}
    return actual


def compare_schema_to_orm(engine: Engine) -> list[str]:
    """Return human-readable issues; empty list means parity OK."""
    expected = expected_orm_columns()
    actual = actual_db_columns(engine)
    issues: list[str] = []

    for table, columns in expected.items():
        if table not in actual:
            issues.append(str(SchemaIssue("missing_table", table, "not present in database")))
            continue
        missing = columns - actual[table]
        if missing:
            issues.append(
                str(
                    SchemaIssue(
                        "missing_column",
                        table,
                        "columns absent: " + ", ".join(sorted(missing)),
                    )
                )
            )

    return issues


def assert_schema_parity(engine: Engine) -> None:
    issues = compare_schema_to_orm(engine)
    if issues:
        joined = "\n".join(f"  - {line}" for line in issues)
        raise AssertionError(f"Schema parity check failed:\n{joined}")
