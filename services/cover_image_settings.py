"""Cover image generation settings (VideoStudio MOSS + legacy Seedance)."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

COVER_IMAGE_BASE_PATH = Config.ROOT_DIR / "config" / "cover_image.yaml"
COVER_IMAGE_LOCAL_PATH = Config.CONFIG_DIR / "cover_image.local.yaml"


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def _mask_secret(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "*" * len(text)
    return f"{text[:4]}...{text[-4:]}"


def load_cover_image_local() -> dict[str, Any]:
    return _load_yaml(COVER_IMAGE_LOCAL_PATH)


def load_merged_cover_image_config() -> dict[str, Any]:
    base = _load_yaml(COVER_IMAGE_BASE_PATH)
    local = load_cover_image_local()
    merged = copy.deepcopy(base)
    for key, value in local.items():
        if key == "videostudio" and isinstance(value, dict):
            block = dict(merged.get("videostudio") or {})
            block.update(value)
            merged["videostudio"] = block
        else:
            merged[key] = value
    env_key = (os.getenv("VIDEOSTUDIO_API_KEY") or "").strip()
    if env_key:
        block = dict(merged.get("videostudio") or {})
        block["api_key"] = env_key
        merged["videostudio"] = block
    return merged


def resolve_videostudio_api_key(cfg: dict[str, Any] | None = None) -> str:
    cfg = cfg or load_merged_cover_image_config()
    block = cfg.get("videostudio") if isinstance(cfg.get("videostudio"), dict) else {}
    return str(block.get("api_key") or "").strip()


def resolve_cover_provider(cfg: dict[str, Any] | None = None) -> str:
    cfg = cfg or load_merged_cover_image_config()
    provider = str(cfg.get("provider") or "auto").strip().lower()
    if provider == "moss":
        return "moss"
    if provider == "seedance":
        return "seedance"
    if resolve_videostudio_api_key(cfg):
        return "moss"
    if (os.getenv("SEEDANCE_API_KEY") or os.getenv("ARK_API_KEY") or "").strip():
        return "seedance"
    return ""


def public_cover_image_settings() -> dict[str, Any]:
    merged = load_merged_cover_image_config()
    block = merged.get("videostudio") if isinstance(merged.get("videostudio"), dict) else {}
    key = resolve_videostudio_api_key(merged)
    return {
        "provider": str(merged.get("provider") or "auto"),
        "effective_provider": resolve_cover_provider(merged) or "",
        "videostudio": {
            "api_base": str(block.get("api_base") or "https://videostudio.alading.tech/api").strip(),
            "workflow": str(block.get("workflow") or "moss_image_v1").strip(),
            "aspect_ratio": str(block.get("aspect_ratio") or "9:16 (Vertical)").strip(),
            "megapixels": float(block.get("megapixels") or 1.5),
            "seed": int(block.get("seed") if block.get("seed") is not None else -1),
            "poll_interval_sec": float(block.get("poll_interval_sec") or 2.0),
            "job_timeout_sec": float(block.get("job_timeout_sec") or 180.0),
        },
        "has_api_key": bool(key),
        "api_key_masked": _mask_secret(key),
        "docs_url": "https://videostudio.alading.tech/api",
        "local_config_path": str(COVER_IMAGE_LOCAL_PATH),
        "has_local_file": COVER_IMAGE_LOCAL_PATH.exists(),
        "seedance_configured": bool(
            (os.getenv("SEEDANCE_API_KEY") or os.getenv("ARK_API_KEY") or "").strip()
        ),
    }


def save_cover_image_settings(payload: dict[str, Any]) -> dict[str, Any]:
    existing = load_cover_image_local()
    local: dict[str, Any] = copy.deepcopy(existing)
    if "provider" in payload:
        provider = str(payload.get("provider") or "auto").strip().lower()
        if provider not in {"auto", "moss", "seedance"}:
            raise ValueError("provider 只能是 auto、moss 或 seedance")
        local["provider"] = provider
    vs_in = payload.get("videostudio") if isinstance(payload.get("videostudio"), dict) else {}
    vs_local = dict(local.get("videostudio") or {})
    if "api_base" in vs_in:
        base = str(vs_in.get("api_base") or "").strip()
        if base:
            vs_local["api_base"] = base
    if "workflow" in vs_in:
        wf = str(vs_in.get("workflow") or "").strip()
        if wf:
            vs_local["workflow"] = wf
    if "aspect_ratio" in vs_in:
        vs_local["aspect_ratio"] = str(vs_in.get("aspect_ratio") or "").strip()
    if "megapixels" in vs_in:
        try:
            vs_local["megapixels"] = float(vs_in.get("megapixels"))
        except (TypeError, ValueError):
            raise ValueError("megapixels 必须是数字") from None
    if "seed" in vs_in:
        try:
            vs_local["seed"] = int(vs_in.get("seed"))
        except (TypeError, ValueError):
            raise ValueError("seed 必须是整数") from None
    if "poll_interval_sec" in vs_in:
        vs_local["poll_interval_sec"] = float(vs_in.get("poll_interval_sec") or 2)
    if "job_timeout_sec" in vs_in:
        vs_local["job_timeout_sec"] = float(vs_in.get("job_timeout_sec") or 180)
    api_key = str(payload.get("api_key") or vs_in.get("api_key") or "").strip()
    if api_key:
        vs_local["api_key"] = api_key
    elif vs_local.get("api_key") or existing.get("videostudio", {}).get("api_key"):
        prev = (existing.get("videostudio") or {}).get("api_key") or vs_local.get("api_key")
        if prev:
            vs_local["api_key"] = prev
    if vs_local:
        local["videostudio"] = vs_local
    COVER_IMAGE_LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(COVER_IMAGE_LOCAL_PATH, "w", encoding="utf-8") as handle:
        yaml.safe_dump(local, handle, allow_unicode=True, sort_keys=False)
    return public_cover_image_settings()