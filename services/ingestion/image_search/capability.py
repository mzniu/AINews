"""Process-wide image search capability (set at startup)."""
from __future__ import annotations

from typing import Literal

ImageSearchCapability = Literal["pgvector", "degraded", "disabled"]

_state: dict[str, object] = {
    "capability": "disabled",
    "pgvector_version": None,
}


def refresh_image_search_capability(engine) -> ImageSearchCapability:
    from src.db.engine import is_sqlite_url
    from src.db.postgres_extensions import ensure_pgvector, pgvector_installed, pgvector_version
    from src.db.image_search_schema import image_search_vector_column_exists

    if is_sqlite_url(engine.url):
        _state["capability"] = "disabled"
        _state["pgvector_version"] = None
        return "disabled"

    ext_ok = pgvector_installed(engine)
    if not ext_ok:
        ext_ok = ensure_pgvector(engine)

    col_ok = image_search_vector_column_exists(engine)
    if ext_ok and col_ok:
        _state["capability"] = "pgvector"
        _state["pgvector_version"] = pgvector_version(engine)
        return "pgvector"

    if ext_ok and not col_ok:
        _state["capability"] = "degraded"
        _state["pgvector_version"] = pgvector_version(engine)
        return "degraded"

    _state["capability"] = "disabled"
    _state["pgvector_version"] = None
    return "disabled"


def get_image_search_capability() -> ImageSearchCapability:
    return _state["capability"]  # type: ignore[return-value]


def get_pgvector_version() -> str | None:
    value = _state.get("pgvector_version")
    return str(value) if value else None
