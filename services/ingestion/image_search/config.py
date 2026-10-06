"""Load config/image_search.yaml (merged with defaults)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

_DEFAULTS: dict[str, Any] = {
    "embedding": {
        "enabled": True,
        "provider": "api",
        "model": "text-embedding-3-small",
        "dimensions": 1536,
        "batch_size": 32,
        "max_requests_per_minute": 120,
        "query_cache_ttl_sec": 300,
    },
    "search": {
        "knn_limit": 80,
        "min_cosine": 0.72,
        "index_min_embedded_ratio": 0.8,
    },
}


def load_image_search_config() -> dict[str, Any]:
    path = Config.CONFIG_DIR / "image_search.yaml"
    if not path.is_file():
        return dict(_DEFAULTS)
    with open(path, "r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    merged = dict(_DEFAULTS)
    for key in ("embedding", "search"):
        block = raw.get(key)
        if isinstance(block, dict):
            merged[key] = {**merged.get(key, {}), **block}
    return merged
