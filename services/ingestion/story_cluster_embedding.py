"""Lightweight text embeddings for story clustering (hashing or API)."""
from __future__ import annotations

import math
import os
import re
import threading
from collections import OrderedDict
from typing import Any

from src.db.models.ingestion import IngestedArticle

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]")
_DEFAULT_CACHE_CAPACITY = 1024
_CACHE: OrderedDict[tuple[str, int], list[float]] = OrderedDict()
_CACHE_LOCK = threading.RLock()
_CACHE_STATS = {"hits": 0, "misses": 0, "evictions": 0}


def _cache_capacity() -> int:
    try:
        return max(0, int(os.getenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", str(_DEFAULT_CACHE_CAPACITY))))
    except (TypeError, ValueError):
        return _DEFAULT_CACHE_CAPACITY


def _trim_cache(capacity: int) -> None:
    while len(_CACHE) > capacity:
        _CACHE.popitem(last=False)
        _CACHE_STATS["evictions"] += 1


def embedding_cache_info() -> dict[str, int]:
    """Return bounded-cache counters for local diagnostics and tests."""
    with _CACHE_LOCK:
        _trim_cache(_cache_capacity())
        return {
            **_CACHE_STATS,
            "current_size": len(_CACHE),
            "capacity": _cache_capacity(),
        }


def clear_embedding_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
        for key in _CACHE_STATS:
            _CACHE_STATS[key] = 0


def build_article_cluster_text(article: IngestedArticle, *, max_chars: int = 800) -> str:
    parts = [
        article.title or "",
        article.summary or "",
        (article.content_text or "")[:max_chars],
    ]
    return "\n".join(part.strip() for part in parts if part and part.strip())


def _tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    tokens = _TOKEN_RE.findall(text)
    bigrams: list[str] = []
    chars = re.sub(r"\s+", "", text)
    for index in range(max(0, len(chars) - 1)):
        bigrams.append(chars[index : index + 2])
    return tokens + bigrams


def hashing_embedding(text: str, *, dimensions: int = 256) -> list[float]:
    cache_key = (text, dimensions)
    with _CACHE_LOCK:
        capacity = _cache_capacity()
        _trim_cache(capacity)
        cached = _CACHE.get(cache_key)
        if cached is not None:
            _CACHE.move_to_end(cache_key)
            _CACHE_STATS["hits"] += 1
            return cached
        _CACHE_STATS["misses"] += 1

    vec = [0.0] * dimensions
    for token in _tokenize(text):
        bucket = hash(token) % dimensions
        vec[bucket] += 1.0
    norm = math.sqrt(sum(value * value for value in vec)) or 1.0
    result = [value / norm for value in vec]
    with _CACHE_LOCK:
        capacity = _cache_capacity()
        _trim_cache(capacity)
        if capacity:
            cached = _CACHE.get(cache_key)
            if cached is not None:
                _CACHE.move_to_end(cache_key)
                return cached
            _CACHE[cache_key] = result
            _trim_cache(capacity)
    return result


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right))


def api_embedding_similarity(left_text: str, right_text: str, *, model: str) -> float | None:
    from services.ingestion.story_cluster_llm import build_language_client, resolve_language_model

    client = build_language_client()
    if client is None:
        return None
    try:
        response = client.embeddings.create(
            model=model,
            input=[left_text, right_text],
        )
        vectors = [row.embedding for row in response.data]
        if len(vectors) != 2:
            return None
        return cosine_similarity(vectors[0], vectors[1])
    except Exception:
        return None


def local_embedding_similarity(left_text: str, right_text: str, *, model_name: str) -> float:
    if not left_text.strip() or not right_text.strip():
        return 0.0
    try:
        from services.ingestion.local_embedding import embed_texts_local

        vectors = embed_texts_local([left_text, right_text], model_name=model_name)
        if len(vectors) != 2:
            return 0.0
        return max(0.0, min(1.0, cosine_similarity(vectors[0], vectors[1])))
    except Exception:
        return 0.0


def text_embedding_similarity(
    left_text: str,
    right_text: str,
    *,
    config: dict[str, Any] | None = None,
    method: str | None = None,
) -> float:
    from services.ingestion.story_cluster_config import load_story_cluster_config

    cfg = (config or load_story_cluster_config()).get("embedding") or {}
    if not cfg.get("enabled", True):
        return 0.0
    if not left_text or not right_text:
        return 0.0

    resolved = (method or cfg.get("method", "hashing")).lower()
    if resolved == "api":
        api_score = api_embedding_similarity(
            left_text,
            right_text,
            model=str(cfg.get("embedding_model", "text-embedding-3-small")),
        )
        if api_score is not None:
            return max(0.0, min(1.0, api_score))
        resolved = "hashing"

    if resolved == "local":
        model_name = str(cfg.get("local_model", "BAAI/bge-small-zh-v1.5"))
        return local_embedding_similarity(left_text, right_text, model_name=model_name)

    dimensions = int(cfg.get("dimensions", 256))
    left_vec = hashing_embedding(left_text, dimensions=dimensions)
    right_vec = hashing_embedding(right_text, dimensions=dimensions)
    return max(0.0, min(1.0, cosine_similarity(left_vec, right_vec)))


def embedding_similarity(
    left: IngestedArticle,
    right: IngestedArticle,
    *,
    config: dict[str, Any] | None = None,
    method: str | None = None,
) -> float:
    left_text = build_article_cluster_text(left)
    right_text = build_article_cluster_text(right)
    return text_embedding_similarity(left_text, right_text, config=config, method=method)
