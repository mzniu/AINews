"""Load watermark_detect.yaml."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_DEFAULTS: dict[str, Any] = {
    "backend": "opencv_smart",
    "mode": "smart",
    "corners": "bottom-right",
    "width_ratio": 0.32,
    "height_ratio": 0.20,
    "padding_px": 6,
    "manual": {
        "default_mode_on_force_corner": "rect",
    },
}


def _config_path() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "watermark_detect.yaml"


@lru_cache(maxsize=1)
def load_watermark_detect_config() -> dict[str, Any]:
    path = _config_path()
    if not path.is_file():
        return dict(_DEFAULTS)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except OSError:
        return dict(_DEFAULTS)
    section = raw.get("watermark_detect") if isinstance(raw, dict) else None
    if not isinstance(section, dict):
        return dict(_DEFAULTS)
    merged = {**_DEFAULTS, **section}
    if isinstance(section.get("manual"), dict):
        merged["manual"] = {**_DEFAULTS["manual"], **section["manual"]}
    return merged
