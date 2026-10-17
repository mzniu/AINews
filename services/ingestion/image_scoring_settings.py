"""Image scoring config: base YAML + local overrides."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

IMAGE_SCORING_BASE_PATH = Config.ROOT_DIR / "config" / "image_scoring.yaml"
IMAGE_SCORING_LOCAL_PATH = Config.CONFIG_DIR / "image_scoring.local.yaml"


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


def load_merged_image_scoring_config() -> dict[str, Any]:
    base = _load_yaml(IMAGE_SCORING_BASE_PATH)
    local = _load_yaml(IMAGE_SCORING_LOCAL_PATH)
    if not local:
        return base
    return _deep_merge(base, local)


_VIDEO_SELECTION_UI_KEYS = (
    "include_asset_library",
    "library_sort_mode",
    "library_min_relevance_score",
    "library_min_score",
    "library_min_cosine",
    "library_phrase_required",
    "library_mmr_enabled",
    "library_mmr_lambda",
    "library_usage_cooldown_days",
    "library_usage_hard_exclude",
    "library_max_per_source_article",
    "library_min_token_hits",
)


def _video_selection_for_ui(cfg: dict[str, Any]) -> dict[str, Any]:
    block = cfg.get("video_selection") or {}
    if not isinstance(block, dict):
        block = {}
    out: dict[str, Any] = {}
    for key in _VIDEO_SELECTION_UI_KEYS:
        if key in block:
            out[key] = block[key]
    if "library_min_relevance_score" not in out and "library_min_score" in out:
        out["library_min_relevance_score"] = out["library_min_score"]
    from services.ingestion.image_search.config import effective_search_min_cosine

    try:
        raw_cos = out.get("library_min_cosine")
        out["library_min_cosine_effective"] = (
            float(raw_cos) if raw_cos is not None else effective_search_min_cosine()
        )
    except (TypeError, ValueError):
        out["library_min_cosine_effective"] = effective_search_min_cosine()
    return out


def get_image_scoring_criteria_settings() -> dict[str, Any]:
    from services.ingestion.image_scoring_presets import (
        DEFAULT_GRADES,
        detect_preset_id,
        dimension_catalog,
        editorial_catalog,
        merge_editorial_from_config,
        merge_grades_from_config,
        merge_spread_from_config,
        merge_weights_from_config,
        preset_catalog,
        spread_catalog,
    )

    cfg = load_merged_image_scoring_config()
    local = _load_yaml(IMAGE_SCORING_LOCAL_PATH)
    weights = merge_weights_from_config(cfg)
    editorial_weights = merge_editorial_from_config(cfg)
    spread_weights = merge_spread_from_config(cfg)
    grades = merge_grades_from_config(cfg)
    profile = str(local.get("profile") or cfg.get("profile") or detect_preset_id(weights))
    if profile != "custom" and profile not in {p["id"] for p in preset_catalog()}:
        profile = detect_preset_id(weights)
    bonus_cfg = cfg.get("bonuses") or {}
    video_sel = cfg.get("video_selection") or {}
    if not isinstance(video_sel, dict):
        video_sel = {}
    return {
        "profile": profile,
        "weights": weights,
        "editorial_weights": editorial_weights,
        "spread_weights": spread_weights,
        "editorial_dimensions": editorial_catalog(),
        "spread_dimensions": spread_catalog(),
        "spread_note": "传播分是可读性加权，不是爆款预测。三分/黄金分割不进主分。",
        "grades": grades,
        "prefer_gif_boost": bool(cfg.get("prefer_gif_boost", False)),
        "gif_boost_points": float(bonus_cfg.get("gif_boost", 25)),
        "animated_bonus": float(bonus_cfg.get("animated", 8)),
        "dimensions": dimension_catalog(),
        "presets": preset_catalog(),
        "weight_sum": round(sum(editorial_weights.values()), 4),
        "spread_weight_sum": round(sum(spread_weights.values()), 4),
        "default_grades": dict(DEFAULT_GRADES),
        "scorer_version": str(cfg.get("scorer_version") or ""),
        "local_config_path": str(IMAGE_SCORING_LOCAL_PATH),
        "has_local_override": IMAGE_SCORING_LOCAL_PATH.exists(),
        "video_include_asset_library": bool(video_sel.get("include_asset_library", True)),
        "video_selection": _video_selection_for_ui(cfg),
        "image_search_min_cosine": _effective_video_min_cosine_for_ui(cfg),
        "image_search_min_cosine_local": _image_search_min_cosine_local_flag(),
        "image_search_local_config_path": str(
            __import__(
                "services.ingestion.image_search.config", fromlist=["IMAGE_SEARCH_LOCAL_PATH"]
            ).IMAGE_SEARCH_LOCAL_PATH
        ),
    }


def _image_search_min_cosine_local_flag() -> bool:
    from services.ingestion.image_search.config import image_search_min_cosine_has_local_override

    return image_search_min_cosine_has_local_override()


def _effective_video_min_cosine_for_ui(cfg: dict[str, Any]) -> float:
    from services.ingestion.image_search.config import effective_search_min_cosine

    video_sel = cfg.get("video_selection") or {}
    if isinstance(video_sel, dict) and video_sel.get("library_min_cosine") is not None:
        try:
            return float(video_sel["library_min_cosine"])
        except (TypeError, ValueError):
            pass
    return effective_search_min_cosine()


def save_image_scoring_criteria_settings(
    *,
    profile: str | None = None,
    weights: dict[str, Any] | None = None,
    editorial_weights: dict[str, Any] | None = None,
    spread_weights: dict[str, Any] | None = None,
    grades: dict[str, Any] | None = None,
    prefer_gif_boost: bool | None = None,
    video_include_asset_library: bool | None = None,
    video_selection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from services.ingestion.image_scoring_presets import (
        IMAGE_SCORING_PRESETS,
        merge_editorial_from_config,
        merge_grades_from_config,
        merge_spread_from_config,
        merge_weights_from_config,
        normalize_editorial_weights,
        normalize_spread_weights,
        normalize_weights,
        validate_grades,
    )

    local = _load_yaml(IMAGE_SCORING_LOCAL_PATH)
    merged = load_merged_image_scoring_config()

    next_weights = merge_weights_from_config(merged)
    next_editorial = merge_editorial_from_config(merged)
    next_spread = merge_spread_from_config(merged)
    next_grades = merge_grades_from_config(merged)

    if profile is not None:
        preset_id = str(profile).strip()
        if preset_id == "custom":
            local["profile"] = "custom"
        elif preset_id in IMAGE_SCORING_PRESETS:
            preset = IMAGE_SCORING_PRESETS[preset_id]
            next_editorial = normalize_editorial_weights(
                preset.get("editorial_weights") or preset.get("weights") or {},
                strict=False,
            )
            next_spread = normalize_spread_weights(
                preset.get("spread_weights") or next_spread,
                strict=False,
            )
            next_weights = normalize_weights(next_editorial, strict=False)
            next_grades = validate_grades(preset.get("grades") or next_grades)
            local["profile"] = preset_id
        else:
            raise ValueError(f"未知配图评分预设: {profile}")

    if weights is not None:
        next_editorial = normalize_editorial_weights(weights, strict=False)
        next_weights = normalize_weights(next_editorial, strict=False)
        local["profile"] = "custom"
    if editorial_weights is not None:
        next_editorial = normalize_editorial_weights(editorial_weights, strict=True)
        next_weights = normalize_weights(next_editorial, strict=False)
        local["profile"] = "custom"
    if spread_weights is not None:
        next_spread = normalize_spread_weights(spread_weights, strict=True)
        if abs(sum(next_spread.values()) - 1.0) > 0.02:
            raise ValueError("传播层权重之和须为 1.0")
        local["profile"] = "custom"

    if grades is not None:
        next_grades = validate_grades(grades)

    if prefer_gif_boost is not None:
        local["prefer_gif_boost"] = bool(prefer_gif_boost)

    video_sel = local.get("video_selection")
    if not isinstance(video_sel, dict):
        video_sel = {}
    if video_include_asset_library is not None:
        video_sel["include_asset_library"] = bool(video_include_asset_library)
    if video_selection is not None:
        if not isinstance(video_selection, dict):
            raise ValueError("video_selection 须为对象")
        sync_min_cosine: float | None = None
        for key, value in video_selection.items():
            if key not in _VIDEO_SELECTION_UI_KEYS:
                continue
            if value is None and key in ("library_min_cosine",):
                video_sel[key] = None
            else:
                video_sel[key] = value
            if key == "library_min_cosine":
                if value is None:
                    sync_min_cosine = None
                else:
                    sync_min_cosine = float(value)
        if "library_min_relevance_score" in video_selection:
            video_sel["library_min_score"] = video_selection["library_min_relevance_score"]
        if "library_min_cosine" in video_selection:
            from services.ingestion.image_search.config import save_search_min_cosine

            save_search_min_cosine(sync_min_cosine)
    if video_sel:
        local["video_selection"] = video_sel

    local["weights"] = next_weights
    local["editorial_weights"] = next_editorial
    local["spread_weights"] = next_spread
    local["grades"] = next_grades
    IMAGE_SCORING_LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(IMAGE_SCORING_LOCAL_PATH, "w", encoding="utf-8") as handle:
        yaml.dump(local, handle, allow_unicode=True, sort_keys=False)
    return get_image_scoring_criteria_settings()
