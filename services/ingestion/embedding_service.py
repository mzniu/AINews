"""API text embeddings for image search."""
from __future__ import annotations

import time
from typing import Any

from loguru import logger

from services.ingestion.image_search.config import load_image_search_config

_QUERY_CACHE: dict[tuple[str, str], tuple[float, list[float]]] = {}


def _embedding_cfg() -> dict[str, Any]:
    return load_image_search_config().get("embedding") or {}


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    cfg = _embedding_cfg()
    if not cfg.get("enabled", True):
        return None
    cleaned = [t.strip() for t in texts if (t or "").strip()]
    if not cleaned:
        return []
    model = str(cfg.get("model", "text-embedding-3-small"))
    from services.ingestion.story_cluster_llm import build_language_client

    client = build_language_client()
    if client is None:
        logger.warning("embedding client unavailable")
        return None
    try:
        response = client.embeddings.create(model=model, input=cleaned)
        return [row.embedding for row in response.data]
    except Exception as exc:
        logger.warning("embedding API failed: {}", exc)
        return None


def embed_query(text: str) -> list[float] | None:
    cfg = _embedding_cfg()
    if not cfg.get("enabled", True):
        return None
    model = str(cfg.get("model", "text-embedding-3-small"))
    key = (model, text.strip())
    ttl = int(cfg.get("query_cache_ttl_sec", 300))
    now = time.time()
    cached = _QUERY_CACHE.get(key)
    if cached and now - cached[0] < ttl:
        return cached[1]
    vectors = embed_texts([text])
    if not vectors:
        return None
    vec = vectors[0]
    _QUERY_CACHE[key] = (now, vec)
    return vec
