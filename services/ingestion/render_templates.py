"""Render templates: builtin YAML + local overrides."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config

RENDER_TEMPLATES_BASE_PATH = Config.ROOT_DIR / "config" / "render_templates.yaml"
RENDER_TEMPLATES_LOCAL_PATH = Config.CONFIG_DIR / "render_templates.local.yaml"

KNOWN_LAYOUT_KINDS = frozenset({"classic_overlay", "chronicle_frame", "poster_news"})


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    return loaded if isinstance(loaded, dict) else {}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _index_templates(items: Any) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    if not isinstance(items, list):
        return indexed
    for item in items:
        if not isinstance(item, dict):
            continue
        tid = str(item.get("id") or "").strip()
        if tid:
            indexed[tid] = copy.deepcopy(item)
    return indexed


def _upgrade_builtin_poster_defaults(base: dict, patch: dict) -> dict:
    """Discard copied defaults in old full editor saves. Keep partial overrides and custom values."""
    if base.get("copy_strategy") != "editorial-v3":
        return patch
    version = patch.get("copy_strategy")
    legacy = not version and patch.get("copy_profile") == "poster_hype"
    if not legacy and version != "editorial-v2":
        return patch
    canvas = patch.get("canvas") or {}
    if canvas.get("width") != 1080 or canvas.get("height") != 1440:
        return patch
    old_layout = {
        "title_top_percent": 8 if legacy else 7,
        "card_top_percent": 33 if legacy else 22,
        "card_bottom_percent": 70.5 if legacy else 72,
        "card_left_percent": 4 if legacy else 2.5,
        "card_right_percent": 96 if legacy else 97.5,
        "body_top_percent": 72.5 if legacy else 74,
        "text_width_percent": 90,
    }
    if not old_layout.keys() <= (patch.get("layout") or {}).keys():
        return patch
    migrated = copy.deepcopy(patch)
    migrated.pop("copy_strategy", None)
    if legacy:
        migrated.pop("copy_profile", None)
    if migrated.get("label") == "海报快讯（3:4 科技）":
        migrated.pop("label")
    defaults = {
        "canvas": {"height": 1440},
        "layout": old_layout,
        "typography": {"title_font_size": 50 if legacy else 80, "summary_font_size": 30 if legacy else 48},
        "chrome": {"badge": "AI NEWS", "issue_label": "TECH BRIEF"},
        "palette": {
            "ink": "#060912", "blue_a": "#1E40FF", "blue_b": "#2E8CFF",
            "violet": "#7C5CFF", "text": "#F0F4FA", "body_text": "#DEE6F2",
        },
    }
    if (patch.get("cover") or {}).get("width") == 1080:
        defaults["cover"] = {"height": 1440}
    for group, values in defaults.items():
        saved = migrated.get(group) or {}
        for key, old in values.items():
            if saved.get(key) == old:
                saved.pop(key)
    return migrated


def load_merged_render_templates() -> dict[str, Any]:
    base = _load_yaml(RENDER_TEMPLATES_BASE_PATH)
    local = _load_yaml(RENDER_TEMPLATES_LOCAL_PATH)
    templates = _index_templates(base.get("templates"))
    local_templates = _index_templates(local.get("templates"))
    order = [str(item.get("id")) for item in (base.get("templates") or []) if isinstance(item, dict) and item.get("id")]
    for tid, patch in local_templates.items():
        if tid in templates:
            if tid == "tech_news_poster":
                patch = _upgrade_builtin_poster_defaults(templates[tid], patch)
            templates[tid] = _deep_merge(templates[tid], patch)
        else:
            templates[tid] = patch
            order.append(tid)
    default_id = str(
        local.get("default_template_id") or base.get("default_template_id") or "flash_news_portrait"
    )
    return {
        "version": int(local.get("version") or base.get("version") or 1),
        "default_template_id": default_id,
        "templates": [templates[tid] for tid in order if tid in templates],
    }


def list_render_templates() -> dict[str, Any]:
    merged = load_merged_render_templates()
    return {
        "default_template_id": merged["default_template_id"],
        "templates": copy.deepcopy(merged["templates"]),
    }


def get_default_template_id() -> str:
    return str(load_merged_render_templates()["default_template_id"])


def get_builtin_default_template_id() -> str:
    """Builtin YAML default (ignores local default_template_id overrides)."""
    base = _load_yaml(RENDER_TEMPLATES_BASE_PATH)
    return str(base.get("default_template_id") or "flash_news_portrait")


def _require_layout_kind(template: dict[str, Any]) -> None:
    kind = str(template.get("layout_kind") or "").strip()
    if kind not in KNOWN_LAYOUT_KINDS:
        raise ValueError(f"unknown_layout_kind: {kind or '(empty)'}")


def get_render_template(template_id: str | None) -> dict[str, Any]:
    merged = load_merged_render_templates()
    wanted = str(template_id or "").strip() or str(merged["default_template_id"])
    for item in merged["templates"]:
        if str(item.get("id")) == wanted:
            _require_layout_kind(item)
            return copy.deepcopy(item)
    raise ValueError(f"unknown_render_template: {wanted}")


def _write_local(data: dict[str, Any]) -> None:
    RENDER_TEMPLATES_LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(RENDER_TEMPLATES_LOCAL_PATH, "w", encoding="utf-8") as handle:
        yaml.dump(data, handle, allow_unicode=True, sort_keys=False)


def set_default_template_id(template_id: str) -> dict[str, Any]:
    get_render_template(template_id)
    local = _load_yaml(RENDER_TEMPLATES_LOCAL_PATH)
    local["default_template_id"] = str(template_id).strip()
    _write_local(local)
    return list_render_templates()


def dump_render_template_yaml(template_id: str) -> str:
    from services.ingestion.render_template_schema import dump_annotated_yaml

    spec = get_render_template(template_id)
    return dump_annotated_yaml(spec, layout_kind=str(spec.get("layout_kind") or ""))


def save_render_template_from_yaml(template_id: str, yaml_text: str) -> dict[str, Any]:
    try:
        parsed = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        raise ValueError(f"invalid_yaml: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("invalid_yaml: mapping required")
    parsed_id = str(parsed.get("id") or "").strip()
    if parsed_id and parsed_id != template_id:
        raise ValueError("template id mismatch")
    current = get_render_template(template_id)
    parsed["id"] = template_id
    if current.get("builtin"):
        parsed["builtin"] = True
    _require_layout_kind(parsed)
    local = _load_yaml(RENDER_TEMPLATES_LOCAL_PATH)
    items = list(local.get("templates") or [])
    found = False
    for index, item in enumerate(items):
        if str(item.get("id")) == template_id:
            items[index] = parsed
            found = True
            break
    if not found:
        items.append(parsed)
    local["templates"] = items
    _write_local(local)
    return get_render_template(template_id)


def save_render_template(template_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    current = get_render_template(template_id)
    merged = _deep_merge(current, patch or {})
    merged["id"] = template_id
    if current.get("builtin"):
        merged["builtin"] = True
    _require_layout_kind(merged)
    local = _load_yaml(RENDER_TEMPLATES_LOCAL_PATH)
    items = list(local.get("templates") or [])
    found = False
    for index, item in enumerate(items):
        if str(item.get("id")) == template_id:
            # Persist the effective poster version so newly customized values survive later reads.
            items[index] = merged if template_id == "tech_news_poster" else _deep_merge(item, patch or {})
            items[index]["id"] = template_id
            found = True
            break
    if not found:
        items.append({"id": template_id, **(patch or {})})
    local["templates"] = items
    _write_local(local)
    return get_render_template(template_id)


def duplicate_render_template(
    template_id: str,
    *,
    new_id: str,
    label: str | None = None,
) -> dict[str, Any]:
    source = get_render_template(template_id)
    tid = str(new_id or "").strip()
    if not tid:
        raise ValueError("new_id is required")
    try:
        get_render_template(tid)
    except ValueError:
        pass
    else:
        raise ValueError(f"render_template_exists: {tid}")
    clone = copy.deepcopy(source)
    clone["id"] = tid
    clone["builtin"] = False
    clone["label"] = label or f"{source.get('label') or tid} 副本"
    local = _load_yaml(RENDER_TEMPLATES_LOCAL_PATH)
    items = list(local.get("templates") or [])
    items.append(clone)
    local["templates"] = items
    _write_local(local)
    return get_render_template(tid)


def delete_render_template(template_id: str) -> dict[str, Any]:
    spec = get_render_template(template_id)
    if spec.get("builtin"):
        raise ValueError("cannot delete builtin render template")
    local = _load_yaml(RENDER_TEMPLATES_LOCAL_PATH)
    items = [item for item in (local.get("templates") or []) if str(item.get("id")) != template_id]
    local["templates"] = items
    if str(local.get("default_template_id")) == template_id:
        local["default_template_id"] = "flash_news_portrait"
    _write_local(local)
    return list_render_templates()
