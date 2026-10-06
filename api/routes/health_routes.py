"""Health check endpoints for desktop shell and monitoring."""
from __future__ import annotations

from fastapi import APIRouter

from src.app_version import get_app_version
from src.db.session import database_backend_label
from src.utils.paths import get_data_dir, is_packaged

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health():
    from services.ingestion.image_search.capability import (
        get_image_search_capability,
        get_pgvector_version,
    )
    from services.ingestion.image_search.stats import image_embedding_stats
    from src.db.engine import get_session_factory

    payload = {
        "status": "ok",
        "version": get_app_version(),
        "data_dir": str(get_data_dir()),
        "packaged": is_packaged(),
        "database_backend": database_backend_label(),
        "image_search_capability": get_image_search_capability(),
        "pgvector_enabled": get_image_search_capability() == "pgvector",
        "pgvector_version": get_pgvector_version(),
    }
    try:
        from src.db.engine import get_engine
        from services.ingestion.image_search.index_job import hnsw_index_status

        with get_session_factory()() as session:
            payload["image_embeddings"] = image_embedding_stats(session)
        payload["image_search_index"] = hnsw_index_status(get_engine())
    except Exception:
        payload["image_embeddings"] = {"eligible": 0, "embedded": 0, "pending": 0}
    return payload


@router.get("/desktop/auth-status")
def desktop_auth_status():
    from services.desktop_auth_status import get_desktop_auth_status

    return get_desktop_auth_status()
