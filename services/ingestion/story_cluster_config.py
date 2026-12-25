"""Load story clustering configuration (rules + AI layers)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "event_match": {
        "mode": "off",
        "version": "event-v1",
        "time_window_hours": 96,
    },
    "title_threshold": 0.72,
    "hours_window": 72,
    "gray_low": 0.55,
    "story_match": {
        "enabled": True,
        "compare_representative": True,
        "max_members": 5,
        "industry_scope": True,
        "match_margin": 0.0,
    },
    "embedding": {
        "enabled": True,
        "method": "hashing",
        "rule_weight": 0.55,
        "embedding_weight": 0.45,
        "embedding_model": "text-embedding-3-small",
        "local_model": "BAAI/bge-small-zh-v1.5",
        "dimensions": 256,
        "refine": {
            "enabled": True,
            "method": "local",
            "blended_low": 0.50,
            "blended_high": 0.82,
            "rule_weight": 0.42,
            "embedding_weight": 0.58,
        },
    },
    "llm": {
        "enabled": True,
        "gray_low": 0.55,
        "gray_high": 0.85,
        "min_confidence": 0.7,
    },
    "review": {
        "enabled": True,
        "scan_limit": 30,
        "merge_candidate_threshold": 0.62,
    },
}

_CONFIG_PATH = Config.ROOT_DIR / "config" / "ingestion_sources.yaml"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_story_cluster_config(override: dict[str, Any] | None = None) -> dict[str, Any]:
    active = dict(_DEFAULTS)
    try:
        from services.ingestion.settings import load_merged_ingestion_config

        merged_defaults = load_merged_ingestion_config().get("defaults") or {}
        story_cfg = merged_defaults.get("story_cluster") or {}
        if isinstance(story_cfg, dict):
            active = _deep_merge(active, story_cfg)
    except Exception:
        if _CONFIG_PATH.exists():
            try:
                raw = yaml.safe_load(_CONFIG_PATH.read_text(encoding="utf-8")) or {}
                defaults = raw.get("defaults") or {}
                story_cfg = defaults.get("story_cluster") or {}
                if isinstance(story_cfg, dict):
                    active = _deep_merge(active, story_cfg)
            except (OSError, yaml.YAMLError):
                pass
    if override:
        active = _deep_merge(active, override)
    explicit_enforcement = str(
        ((override or {}).get("event_match") or {}).get("mode", "")
    ).strip().lower() == "enforce"
    if active.get("event_match", {}).get("mode") == "enforce" and not explicit_enforcement:
        active = _deep_merge(active, {"event_match": {"mode": "shadow"}})
    return active
