from __future__ import annotations

from functools import lru_cache
from typing import Any

import yaml

from src.utils.paths import get_resource_dir, get_runtime_config_path


def default_viral_ref_settings() -> dict[str, Any]:
    return {
        "upload": {
            "max_bytes": 209715200,
            "max_duration_sec": 600,
            "allowed_ext": [".mp4", ".mov", ".webm", ".mkv"],
        },
        "analyze": {
            "motion_cuts": True,
            "motion_diff_thresh": 5.0,
            "motion_debounce_frames": 12,
            "motion_scale_w": 192,
            "motion_scale_h": 108,
            "motion_frame_stride": None,
            "motion_auto_stride_duration_sec": 120,
            "keyframe_lead_frames": 3,
            "scene_threshold": 0.32,
            "fallback_segment_sec": 3.5,
            "min_segment_sec": 0.2,
            "max_segment_sec": 12.0,
            "extract_keyframes": True,
        },
        "understand": {
            "asr": True,
            "vision": True,
            "asr_model": "fun-asr-flash",
        },
        "remix": {
            "max_flash_slots": 5,
            "duration_scale_cap": 1.0,
            "max_total_sec": 90,
            "prefer_playbook": True,
            "auto_render_on_draft": False,
        },
        "script": {
            "min_chars": 40,
            "max_chars": 4000,
            "chars_per_sec": 4.5,
        },
        "dashboard": {"recent_jobs_limit": 5},
    }


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


@lru_cache(maxsize=1)
def load_viral_ref_settings() -> dict[str, Any]:
    settings = default_viral_ref_settings()
    bundled = get_resource_dir() / "config" / "viral_ref.yaml"
    runtime = get_runtime_config_path("viral_ref.yaml")
    for path in (bundled, runtime):
        if not path.is_file():
            continue
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(loaded, dict):
            settings = _deep_merge(settings, loaded)
    return settings
