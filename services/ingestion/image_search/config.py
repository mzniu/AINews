"""Load config/image_search.yaml (merged with defaults)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

IMAGE_SEARCH_LOCAL_PATH = Config.CONFIG_DIR / "image_search.local.yaml"

_DEFAULTS: dict[str, Any] = {
    "embedding": {
        "enabled": True,
        "provider": "api",
        "model": "text-embedding-3-small",
        "base_url": "",
        "api_key": "",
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


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_image_search_config() -> dict[str, Any]:
    from src.utils.paths import get_runtime_config_path

    base_path = get_runtime_config_path("image_search.yaml")
    raw = _load_yaml(base_path)
    local = _load_yaml(IMAGE_SEARCH_LOCAL_PATH)
    merged = dict(_DEFAULTS)
    for source in (raw, local):
        for key in ("embedding", "search"):
            block = source.get(key)
            if isinstance(block, dict):
                merged[key] = {**merged.get(key, {}), **block}
    emb = merged.get("embedding") or {}
    if str(emb.get("provider", "")).strip().lower() == "local":
        if emb.get("local_model"):
            emb["model"] = emb["local_model"]
        if emb.get("local_dimensions") is not None:
            emb["dimensions"] = int(emb["local_dimensions"])
        merged["embedding"] = emb
    return merged
