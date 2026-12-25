"""Adapter registry and YAML loader."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Type

import yaml

from services.ingestion.adapters.aiera_articles import AieraArticlesAdapter
from services.ingestion.adapters.aiera_asi import AieraAsiAdapter
from services.ingestion.adapters.aitnt_news import AitntNewsAdapter
from services.ingestion.adapters.aibase_news import AibaseNewsAdapter
from services.ingestion.adapters.ifeng_news import IfengNewsAdapter
from services.ingestion.adapters.ithome_news import IthomeNewsAdapter
from services.ingestion.adapters.kr36_news import Kr36NewsAdapter
from services.ingestion.adapters.leiphone_news import LeiphoneNewsAdapter
from services.ingestion.adapters.qbitai_news import QbitaiNewsAdapter
from services.ingestion.adapters.qq_news import QqNewsAdapter
from services.ingestion.adapters.sina_tech_news import SinaTechNewsAdapter
from services.ingestion.adapters.techcrunch_news import TechcrunchNewsAdapter
from services.ingestion.adapters.venturebeat_news import VenturebeatNewsAdapter
from services.ingestion.adapters.wallstreetcn_news import WallstreetcnNewsAdapter
from services.ingestion.adapters.yicai_news import YicaiNewsAdapter
from src.db.models.ingestion import IngestionSource
from src.utils.config import Config

ADAPTER_CLASSES: Dict[str, Type] = {
    "aiera_articles": AieraArticlesAdapter,
    "aiera_asi": AieraAsiAdapter,
    "aitnt_news": AitntNewsAdapter,
    "aibase_news": AibaseNewsAdapter,
    "ifeng_news": IfengNewsAdapter,
    "ithome_news": IthomeNewsAdapter,
    "kr36_news": Kr36NewsAdapter,
    "leiphone_news": LeiphoneNewsAdapter,
    "qbitai_news": QbitaiNewsAdapter,
    "qq_news": QqNewsAdapter,
    "sina_tech_news": SinaTechNewsAdapter,
    "techcrunch_news": TechcrunchNewsAdapter,
    "venturebeat_news": VenturebeatNewsAdapter,
    "wallstreetcn_news": WallstreetcnNewsAdapter,
    "yicai_news": YicaiNewsAdapter,
}

INGESTION_CONFIG_PATH = Config.ROOT_DIR / "config" / "ingestion_sources.yaml"


def load_ingestion_yaml() -> dict:
    from services.ingestion.settings import load_merged_ingestion_config

    return load_merged_ingestion_config()


def merge_source_config(source: dict, defaults: dict) -> dict:
    """Per-source config over defaults; explicit null in DB/YAML falls back to default."""
    merged = {**defaults, **source}
    for key, default_val in defaults.items():
        if merged.get(key) is None and default_val is not None:
            merged[key] = default_val
    return merged


def sync_sources_to_db(session) -> list[IngestionSource]:
    from services.ingestion.settings import normalize_ingestion_defaults

    data = load_ingestion_yaml()
    defaults = normalize_ingestion_defaults(data.get("defaults"))
    results: list[IngestionSource] = []
    active_ids: set[str] = set()
    for raw in data.get("sources") or []:
        cfg = merge_source_config(raw, defaults)
        source_id = cfg["id"]
        active_ids.add(source_id)
        row = session.get(IngestionSource, source_id)
        if row is None:
            row = IngestionSource(
                id=source_id,
                slug=cfg.get("slug", source_id),
                display_name=cfg.get("display_name", source_id),
                adapter_class=cfg.get("adapter", "aitnt_news"),
            )
            session.add(row)
        row.slug = cfg.get("slug", source_id)
        row.display_name = cfg.get("display_name", source_id)
        row.adapter_class = cfg.get("adapter", "aitnt_news")
        row.enabled = bool(cfg.get("enabled", True))
        row.schedule_cron = cfg.get("schedule_cron") or defaults.get("schedule_cron", "0 * * * *")
        row.config_json = json.dumps(cfg, ensure_ascii=False)
        results.append(row)
    for row in session.query(IngestionSource).all():
        if row.id not in active_ids:
            row.enabled = False
    session.commit()
    return results


def build_adapter(source: IngestionSource):
    cfg = json.loads(source.config_json or "{}")
    adapter_name = source.adapter_class
    cls = ADAPTER_CLASSES.get(adapter_name)
    if cls is None:
        raise ValueError(f"Unknown adapter: {adapter_name}")
    kwargs: dict[str, Any] = {
        "source_id": source.id,
        "base_url": cfg.get("base_url", ""),
        "channel_id": cfg.get("channel_id"),
        "category_id": cfg.get("category_id"),
        "list_referer": cfg.get("list_url"),
    }
    if adapter_name in ("qq_news", "yicai_news"):
        if cfg.get("list_theme"):
            kwargs["list_theme"] = cfg.get("list_theme")
        if cfg.get("list_keywords"):
            kwargs["list_keywords"] = cfg.get("list_keywords")
    if cfg.get("api_base_url"):
        kwargs["api_base_url"] = cfg.get("api_base_url")
    if cfg.get("list_mode"):
        kwargs["list_mode"] = cfg.get("list_mode")
    return cls(**kwargs)


def get_source_config(source: IngestionSource) -> dict[str, Any]:
    from services.ingestion.settings import normalize_ingestion_defaults

    cfg = json.loads(source.config_json or "{}")
    data = load_ingestion_yaml()
    defaults = normalize_ingestion_defaults(data.get("defaults"))
    return merge_source_config(cfg, defaults)
