"""API text embeddings for image search."""
from __future__ import annotations

import os
import time
from typing import Any

from loguru import logger
from openai import OpenAI

from services.ingestion.image_search.config import load_image_search_config

_QUERY_CACHE: dict[tuple[str, str], tuple[float, list[float]]] = {}


def _embedding_cfg() -> dict[str, Any]:
    return load_image_search_config().get("embedding") or {}


def build_embedding_client() -> OpenAI | None:
    """
    Embedding API is separate from chat LLM (DeepSeek has no /embeddings).
    Configure via data/config/image_search.local.yaml or EMBEDDING_* / OPENAI_* env.
    """
    cfg = _embedding_cfg()
    api_key = (
        str(cfg.get("api_key") or "").strip()
        or os.getenv("EMBEDDING_API_KEY", "").strip()
        or os.getenv("OPENAI_API_KEY", "").strip()
    )
    if not api_key or api_key == "your_deepseek_api_key_here":
        return None

    base_url = (
        str(cfg.get("base_url") or "").strip()
        or os.getenv("EMBEDDING_BASE_URL", "").strip()
        or os.getenv("OPENAI_BASE_URL", "").strip()
        or "https://api.openai.com/v1"
    )
    return OpenAI(api_key=api_key, base_url=base_url)


def _expected_dimensions() -> int:
    return int(_embedding_cfg().get("dimensions", 1536))


def _validate_dimensions(vectors: list[list[float]], *, model: str) -> list[list[float]] | None:
    dim = _expected_dimensions()
    for vec in vectors:
        if len(vec) != dim:
            logger.warning(
                "embedding dimension mismatch: got {} expected {} (model={})",
                len(vec),
                dim,
                model,
            )
            return None
    return vectors


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    cfg = _embedding_cfg()
    if not cfg.get("enabled", True):
        return None
    cleaned = [t.strip() for t in texts if (t or "").strip()]
    if not cleaned:
        return []
    model = str(cfg.get("model", "text-embedding-3-small"))
    provider = str(cfg.get("provider", "api")).strip().lower()

    if provider == "local":
        try:
            from services.ingestion.local_embedding import embed_texts_local

            vectors = embed_texts_local(cleaned, model_name=model)
            return _validate_dimensions(vectors, model=model)
        except Exception as exc:
            logger.warning("local embedding failed: {}", exc)
            return None

    client = build_embedding_client()
    if client is None:
        logger.warning(
            "embedding client unavailable (set EMBEDDING_API_KEY or "
            "config/image_search.local.yaml embedding.api_key; chat LLM key is not used)"
        )
        return None
    try:
        response = client.embeddings.create(model=model, input=cleaned)
        vectors = [row.embedding for row in response.data]
        return _validate_dimensions(vectors, model=model)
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
