"""Startup hook for image search schema + pgvector."""
from __future__ import annotations

from loguru import logger

from services.ingestion.image_search.capability import refresh_image_search_capability
from src.db.engine import get_engine
from src.db.image_search_schema import ensure_image_search_columns
from src.db.postgres_extensions import ensure_pgvector


def initialize_image_search() -> None:
    engine = get_engine()
    ensure_image_search_columns(engine)
    try:
        ensure_pgvector(engine)
    except Exception as exc:
        logger.warning("pgvector extension setup failed: {}", exc)
    capability = refresh_image_search_capability(engine)
    logger.info("Image search capability: {}", capability)
    if capability == "pgvector":
        from services.ingestion.image_search.index_job import ensure_hnsw_index

        index_status = ensure_hnsw_index(engine)
        logger.info("Image search HNSW index: {}", index_status)
