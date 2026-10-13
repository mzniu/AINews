"""Load/save article scoring rule signal lists (local YAML) and dry-run preview."""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

import yaml

from services.ingestion.article_scorer import score_article
from services.ingestion.publish_tier import compute_publish_tier
from services.ingestion.scoring_rules_registry import (
    EDITABLE_TOP_LEVEL_KEYS,
    MAX_SIGNAL_LIST_ITEMS,
    MAX_SIGNAL_TOKEN_LEN,
    signal_list_catalog,
)
from services.ingestion.scoring_settings import (
    SCORING_BASE_PATH,
    SCORING_LOCAL_PATH,
    _deep_merge,
    _load_local_yaml,
    load_merged_scoring_config,
)
from services.ingestion.viral_scorer import score_viral_potential

SCHEMA_VERSION = 1


def _load_base_yaml() -> dict[str, Any]:
    if not SCORING_BASE_PATH.exists():
        return {}
    with open(SCORING_BASE_PATH, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def normalize_string_list(items: Any, *, field: str) -> list[str]:
    if not isinstance(items, list):
        raise ValueError(f"{field} 必须为字符串数组")
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        token = str(raw).strip()
        if not token:
            raise ValueError(f"{field} 含空词条")
        if len(token) > MAX_SIGNAL_TOKEN_LEN:
            raise ValueError(f"{field} 词条过长（>{MAX_SIGNAL_TOKEN_LEN}）")
        if token in seen:
            continue
        seen.add(token)
        out.append(token)
    if len(out) > MAX_SIGNAL_LIST_ITEMS:
        raise ValueError(f"{field} 词条过多（>{MAX_SIGNAL_LIST_ITEMS}）")
    return out


def validate_scoring_rules_patch(patch: dict[str, Any]) -> None:
    if not isinstance(patch, dict) or not patch:
        raise ValueError("patch 不能为空")
    for key, value in patch.items():
        if key not in EDITABLE_TOP_LEVEL_KEYS:
            raise ValueError(f"键 {key} is not editable via rules API（请用对应专用设置）")
        normalize_string_list(value, field=key)


def _write_local_yaml(local: dict[str, Any]) -> None:
    SCORING_LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(SCORING_LOCAL_PATH, "w", encoding="utf-8") as handle:
        yaml.dump(local, handle, allow_unicode=True, sort_keys=False)


def save_scoring_rules_patch(patch: dict[str, Any]) -> dict[str, Any]:
    validate_scoring_rules_patch(patch)
    local = _load_local_yaml()
    for key, value in patch.items():
        local[key] = normalize_string_list(value, field=key)
    _write_local_yaml(local)
    return get_scoring_rules_settings()


def _list_source(key: str, base: dict[str, Any], local: dict[str, Any]) -> str:
    if key in local:
        return "local"
    if key in base:
        return "base"
    return "default"


def _merged_list_values(key: str, merged: dict[str, Any]) -> list[str]:
    raw = merged.get(key)
    if not isinstance(raw, list):
        return []
    return [str(x).strip() for x in raw if str(x).strip()]


def get_scoring_rules_settings() -> dict[str, Any]:
    base = _load_base_yaml()
    local = _load_local_yaml()
    merged = load_merged_scoring_config()
    signal_lists = []
    for meta in signal_list_catalog():
        key = meta["key"]
        signal_lists.append(
            {
                **meta,
                "values": _merged_list_values(key, merged),
                "source": _list_source(key, base, local),
            }
        )
    local_rules = {k: local[k] for k in EDITABLE_TOP_LEVEL_KEYS if k in local}
    return {
        "schema_version": SCHEMA_VERSION,
        "signal_lists": signal_lists,
        "local": local_rules,
        "local_config_path": str(SCORING_LOCAL_PATH),
        "has_local_override": SCORING_LOCAL_PATH.exists(),
    }


def _dimension_rows(dimensions: list[Any]) -> list[dict[str, Any]]:
    rows = []
    for dim in dimensions:
        rows.append(
            {
                "key": dim.key,
                "label": dim.label,
                "score": dim.score,
                "weight": dim.weight,
                "weighted": dim.weighted,
                "signals": list(dim.signals or []),
            }
        )
    return rows


def preview_article_scoring(
    *,
    title: str,
    summary: str | None = None,
    content_text: str | None = None,
    keywords: list[str] | None = None,
    published_at: datetime | None = None,
    image_count: int = 0,
    rules_patch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = load_merged_scoring_config()
    if rules_patch:
        validate_scoring_rules_patch(rules_patch)
        overlay = {k: normalize_string_list(v, field=k) for k, v in rules_patch.items()}
        cfg = _deep_merge(cfg, overlay)

    industry = score_article(
        title=title,
        summary=summary,
        content_text=content_text,
        keywords=keywords,
        published_at=published_at,
        image_count=image_count,
        hot_radar_match=None,
        config=cfg,
    )
    prominence = next((d.score for d in industry.dimensions if d.key == "prominence"), 0.0)
    viral = score_viral_potential(
        title=title,
        summary=summary,
        content_text=content_text,
        prominence_score=prominence,
        hot_radar_match=None,
        config=cfg,
    )
    tier = compute_publish_tier(
        industry_grade=industry.grade,
        industry_total=industry.total,
        viral_grade=viral.grade,
        hook_gate_passed=viral.hook_gate.passed,
        config=cfg,
    )
    return {
        "industry_total": industry.total,
        "industry_grade": industry.grade,
        "viral_total": viral.total,
        "viral_grade": viral.grade,
        "publish_tier": tier,
        "dimensions": _dimension_rows(industry.dimensions),
        "bonuses": copy.deepcopy(industry.bonuses),
        "penalties": copy.deepcopy(industry.penalties),
        "viral_motives": [
            {
                "key": m.key,
                "label": m.label,
                "score": m.score,
                "weighted": m.weighted,
                "signals": list(m.signals or []),
            }
            for m in viral.motives
        ],
        "hook_gate_passed": viral.hook_gate.passed,
    }
