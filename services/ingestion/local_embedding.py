"""On-device text embeddings (fastembed / ONNX)."""
from __future__ import annotations

import os
from functools import lru_cache

from loguru import logger

if not os.environ.get("HF_ENDPOINT", "").strip():
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")


@lru_cache(maxsize=1)
def _text_embedding_model(model_name: str):
    try:
        from fastembed import TextEmbedding
    except ImportError as exc:
        raise RuntimeError(
            "本地 embedding 需要安装 fastembed：pip install fastembed"
        ) from exc
    logger.info("Loading local embedding model: {}", model_name)
    return TextEmbedding(model_name=model_name)


def embed_texts_local(texts: list[str], *, model_name: str) -> list[list[float]]:
    if not texts:
        return []
    model = _text_embedding_model(model_name)
    vectors: list[list[float]] = []
    for batch in model.embed(texts):
        vectors.append([float(x) for x in batch])
    return vectors
