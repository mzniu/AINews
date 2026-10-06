"""Single source for /api/health version (desktop sets AINEWS_APP_VERSION)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from src.utils.config import Config
from src.utils.paths import get_resource_dir

_FALLBACK = "1.0.15"


def _read_version_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return None
    return text.splitlines()[0].strip()


def get_app_version() -> str:
    env = (os.environ.get("AINEWS_APP_VERSION") or "").strip()
    if env:
        return env
    bundled = get_resource_dir() / "config" / "app_version.txt"
    bundled_version = _read_version_file(bundled)
    if bundled_version:
        return bundled_version
    cfg_path = Config.CONFIG_DIR / "app_version.txt"
    user_version = _read_version_file(cfg_path)
    if user_version:
        return user_version
    tauri_conf = Config.ROOT_DIR / "desktop" / "src-tauri" / "tauri.conf.json"
    if tauri_conf.is_file():
        try:
            data = json.loads(tauri_conf.read_text(encoding="utf-8"))
            version = str(data.get("version") or "").strip()
            if version:
                return version
        except (json.JSONDecodeError, OSError):
            pass
    return _FALLBACK
