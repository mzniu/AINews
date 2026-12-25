"""Knowledge graph config: tracked defaults plus a local enabled switch."""
from __future__ import annotations

from typing import Any

import yaml

from src.utils.config import Config

BASE_PATH = Config.ROOT_DIR / "config" / "knowledge_graph.yaml"
LOCAL_PATH = Config.CONFIG_DIR / "knowledge_graph.local.yaml"

_DEFAULTS = {
    "enabled": False,
    "daily_extract_cap": 40,
    "max_pending": 100,
    "min_content_chars": 200,
    "min_alias_chars": 3,
    "seed_organizations": [],
    "embedding": {
        "model": "text-embedding-3-small",
        "dimensions": 1536,
        "candidate_cosine": 0.92,
    },
}


def load_knowledge_graph_config() -> dict[str, Any]:
    base = yaml.safe_load(BASE_PATH.read_text(encoding="utf-8")) if BASE_PATH.is_file() else {}
    base = base or {}
    local: dict[str, Any] = {}
    if LOCAL_PATH.is_file():
        local = yaml.safe_load(LOCAL_PATH.read_text(encoding="utf-8")) or {}
    merged = {**_DEFAULTS, **base, **local}
    merged["embedding"] = {
        **_DEFAULTS["embedding"],
        **(base.get("embedding") or {}),
        **(local.get("embedding") or {}),
    }
    merged["seed_organizations"] = list(
        local.get("seed_organizations", base.get("seed_organizations") or [])
    )
    return merged


def _write_local(updates: dict[str, Any]) -> dict[str, Any]:
    local: dict[str, Any] = {}
    if LOCAL_PATH.is_file():
        local = yaml.safe_load(LOCAL_PATH.read_text(encoding="utf-8")) or {}
    local.update(updates)
    LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_PATH.write_text(
        yaml.safe_dump(local, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return load_knowledge_graph_config()


def set_knowledge_graph_enabled(enabled: bool) -> dict[str, Any]:
    return _write_local({"enabled": bool(enabled)})


def set_daily_extract_cap(cap: int) -> dict[str, Any]:
    value = int(cap)
    if value < 1 or value > 500:
        raise ValueError("daily extract cap must be from 1 to 500")
    return _write_local({"daily_extract_cap": value})


def status_payload(session=None) -> dict[str, Any]:
    cfg = load_knowledge_graph_config()
    done_today = pending = failed = 0
    if session is not None:
        from services.knowledge_graph.jobs import job_counts

        done_today, pending, failed = job_counts(session)
    return {
        "enabled": bool(cfg.get("enabled")),
        "done_today": done_today,
        "daily_extract_cap": int(cfg.get("daily_extract_cap", 40)),
        "pending": pending,
        "failed": failed,
        "pgvector": _pgvector_ready(),
    }


def _pgvector_ready() -> bool:
    try:
        from src.db.engine import get_engine
        from src.db.postgres_extensions import pgvector_installed

        return bool(pgvector_installed(get_engine()))
    except Exception:
        return False
