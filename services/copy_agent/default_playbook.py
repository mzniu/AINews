"""Built-in copy playbook when no PlaybookVersion body is attached."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from src.utils.config import Config

DEFAULT_PLAYBOOK_BASE = Config.ROOT_DIR / "config" / "default_copy_playbook.yaml"
DEFAULT_PLAYBOOK_LOCAL = Config.CONFIG_DIR / "default_copy_playbook.local.yaml"


def _load_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


@lru_cache(maxsize=1)
def load_default_playbook_body() -> str:
    base = _load_yaml(DEFAULT_PLAYBOOK_BASE)
    local = _load_yaml(DEFAULT_PLAYBOOK_LOCAL)
    body = str(local.get("body") or base.get("body") or "").strip()
    return body


def clear_default_playbook_cache() -> None:
    load_default_playbook_body.cache_clear()
