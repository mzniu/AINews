"""Ingestion crawl settings: base YAML + local overrides."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

INGESTION_BASE_PATH = Config.ROOT_DIR / "config" / "ingestion_sources.yaml"
INGESTION_LOCAL_PATH = Config.CONFIG_DIR / "ingestion.local.yaml"

DEFAULT_WORKER = {
    "poll_interval_sec": 5,
}

DEFAULT_DEFAULTS = {
    "schedule_cron": "0 * * * *",
    "timezone": "Asia/Shanghai",
    "max_list_pages": 2,
    "max_new_articles_per_run": 30,
    "request_delay_sec": 2,
    "use_playwright": False,
    "download_images": True,
    "max_images_per_article": 20,
    "max_image_bytes": 10485760,
    "stop_after_existing": 5,
    "ingest_performance": {
        "auto_llm_for_sa_on_ingest": False,
        "story_cluster_llm_on_ingest": False,
    },
    "story_cluster": {
        "enabled": True,
        "title_threshold": 0.72,
        "hours_window": 72,
        "gray_low": 0.55,
        "embedding": {
            "enabled": True,
            "method": "hashing",
            "rule_weight": 0.55,
            "embedding_weight": 0.45,
            "dimensions": 256,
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
    },
}


def normalize_ingestion_defaults(defaults: dict[str, Any] | None) -> dict[str, Any]:
    """Merge base defaults so settings API always returns full crawl + cluster shape."""
    return _deep_merge(DEFAULT_DEFAULTS, defaults or {})


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_ingestion_local() -> dict[str, Any]:
    return _load_yaml(INGESTION_LOCAL_PATH)


def load_ingestion_base() -> dict[str, Any]:
    data = _load_yaml(INGESTION_BASE_PATH)
    if not data:
        return {"version": 1, "defaults": dict(DEFAULT_DEFAULTS), "sources": []}
    defaults = normalize_ingestion_defaults({**DEFAULT_DEFAULTS, **(data.get("defaults") or {})})
    data["defaults"] = defaults
    return data


def merge_ingestion_config(base: dict[str, Any], local: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    if local.get("defaults"):
        merged["defaults"] = _deep_merge(merged.get("defaults") or {}, local["defaults"])
    if local.get("worker"):
        merged["worker"] = _deep_merge(merged.get("worker") or dict(DEFAULT_WORKER), local["worker"])

    local_sources = local.get("sources") or {}
    if local_sources:
        sources_out = []
        for src in merged.get("sources") or []:
            sid = src.get("id")
            if sid and sid in local_sources:
                sources_out.append(_deep_merge(src, local_sources[sid]))
            else:
                sources_out.append(copy.deepcopy(src))
        merged["sources"] = sources_out
    merged["worker"] = {**DEFAULT_WORKER, **(merged.get("worker") or {})}
    return merged


def load_merged_ingestion_config() -> dict[str, Any]:
    base = load_ingestion_base()
    local = load_ingestion_local()
    merged = merge_ingestion_config(base, local)
    from services.industry.config_loader import ingestion_from_effective_cache

    effective = ingestion_from_effective_cache()
    if effective:
        if effective.get("defaults"):
            merged["defaults"] = _deep_merge(
                merged.get("defaults") or {}, effective["defaults"]
            )
        if effective.get("sources"):
            merged["sources"] = copy.deepcopy(effective["sources"])
    return merged


def save_ingestion_local(payload: dict[str, Any]) -> dict[str, Any]:
    local = {
        "version": payload.get("version", 1),
        "worker": payload.get("worker") or dict(DEFAULT_WORKER),
        "defaults": payload.get("defaults") or {},
        "sources": payload.get("sources") or {},
    }
    INGESTION_LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(INGESTION_LOCAL_PATH, "w", encoding="utf-8") as handle:
        yaml.dump(local, handle, allow_unicode=True, sort_keys=False)
    return local


def public_ingestion_settings() -> dict[str, Any]:
    """Same merged ingestion config as sync_sources_to_db (base + local + industry pack)."""
    merged = load_merged_ingestion_config()
    local = load_ingestion_local()
    source_overrides = local.get("sources") or {}
    sources_public = []
    for src in merged.get("sources") or []:
        sid = src.get("id")
        sources_public.append(
            {
                "id": sid,
                "display_name": src.get("display_name", sid),
                "enabled": bool(src.get("enabled", True)),
                "schedule_cron": src.get("schedule_cron"),
                "adapter": src.get("adapter"),
                "base_url": src.get("base_url"),
                "list_url": src.get("list_url"),
                "max_list_pages": src.get("max_list_pages"),
                "max_new_articles_per_run": src.get("max_new_articles_per_run"),
                "request_delay_sec": src.get("request_delay_sec"),
                "download_images": src.get("download_images"),
                "max_images_per_article": src.get("max_images_per_article"),
                "stop_after_existing": src.get("stop_after_existing"),
                "has_local_override": sid in source_overrides,
            }
        )
    return {
        "version": merged.get("version", 1),
        "worker": merged.get("worker") or dict(DEFAULT_WORKER),
        "defaults": normalize_ingestion_defaults(merged.get("defaults")),
        "sources": sources_public,
        "base_config_path": str(INGESTION_BASE_PATH),
        "local_config_path": str(INGESTION_LOCAL_PATH),
        "has_local_file": INGESTION_LOCAL_PATH.exists(),
    }


def extract_defaults_for_local(payload_defaults: dict[str, Any] | None) -> dict[str, Any]:
    """Persist only settings-page editable default fields into ingestion.local.yaml."""
    src = normalize_ingestion_defaults(payload_defaults)
    perf = src.get("ingest_performance") or {}
    cluster = src.get("story_cluster") or {}
    llm = cluster.get("llm") or {}
    embedding = cluster.get("embedding") or {}
    return {
        "schedule_cron": src.get("schedule_cron"),
        "request_delay_sec": src.get("request_delay_sec"),
        "max_list_pages": src.get("max_list_pages"),
        "max_new_articles_per_run": src.get("max_new_articles_per_run"),
        "stop_after_existing": src.get("stop_after_existing"),
        "max_images_per_article": src.get("max_images_per_article"),
        "download_images": src.get("download_images"),
        "ingest_performance": {
            "auto_llm_for_sa_on_ingest": bool(perf.get("auto_llm_for_sa_on_ingest", False)),
            "story_cluster_llm_on_ingest": bool(perf.get("story_cluster_llm_on_ingest", False)),
        },
        "story_cluster": {
            "enabled": bool(cluster.get("enabled", True)),
            "title_threshold": float(cluster.get("title_threshold", 0.72)),
            "hours_window": int(cluster.get("hours_window", 72)),
            "gray_low": float(cluster.get("gray_low", 0.55)),
            "llm": {
                "enabled": bool(llm.get("enabled", True)),
                "min_confidence": float(llm.get("min_confidence", 0.7)),
            },
            "embedding": {
                "enabled": bool(embedding.get("enabled", True)),
                "method": str(embedding.get("method", "hashing")),
            },
        },
    }


def build_local_from_public(payload: dict[str, Any]) -> dict[str, Any]:
    """Extract only overridable fields for local yaml."""
    source_overrides: dict[str, Any] = {}
    for src in payload.get("sources") or []:
        sid = src.get("id")
        if not sid:
            continue
        source_overrides[sid] = {
            "enabled": bool(src.get("enabled", True)),
            "schedule_cron": src.get("schedule_cron"),
            "max_list_pages": src.get("max_list_pages"),
            "max_new_articles_per_run": src.get("max_new_articles_per_run"),
            "request_delay_sec": src.get("request_delay_sec"),
            "download_images": src.get("download_images"),
            "max_images_per_article": src.get("max_images_per_article"),
            "stop_after_existing": src.get("stop_after_existing"),
        }
    return {
        "version": payload.get("version", 1),
        "worker": payload.get("worker") or dict(DEFAULT_WORKER),
        "defaults": extract_defaults_for_local(payload.get("defaults")),
        "sources": source_overrides,
    }
