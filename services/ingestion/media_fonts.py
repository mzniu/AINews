"""Media font catalog for render templates (Remotion + PIL cover preview)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from src.utils.config import Config
from src.utils.paths import get_runtime_config_path

MEDIA_FONT_DIR = Config.ROOT_DIR / "static" / "fonts" / "media"
_BUNDLED_MEDIA_FONTS_PATH = Config.ROOT_DIR / "config" / "media_fonts.yaml"


def media_fonts_catalog_path() -> Path:
    """Writable runtime override, else bundled catalog under AINEWS_RESOURCE_DIR."""
    runtime = get_runtime_config_path("media_fonts.yaml")
    if runtime.is_file():
        return runtime
    return _BUNDLED_MEDIA_FONTS_PATH


def bootstrap_media_font_catalog() -> None:
    """Copy bundled catalog into data/config when missing or older (desktop upgrades)."""
    if not _BUNDLED_MEDIA_FONTS_PATH.is_file():
        return
    runtime = get_runtime_config_path("media_fonts.yaml")
    runtime.parent.mkdir(parents=True, exist_ok=True)
    if not runtime.is_file():
        runtime.write_bytes(_BUNDLED_MEDIA_FONTS_PATH.read_bytes())
        load_media_font_catalog.cache_clear()
        return
    try:
        bundled_mtime = _BUNDLED_MEDIA_FONTS_PATH.stat().st_mtime
        runtime_mtime = runtime.stat().st_mtime
        if bundled_mtime > runtime_mtime + 1:
            runtime.write_bytes(_BUNDLED_MEDIA_FONTS_PATH.read_bytes())
            load_media_font_catalog.cache_clear()
    except OSError:
        pass

_BUILTIN_REMOTION_IDS = frozenset(
    {"noto_sans_sc", "noto_sans_sc_bold", "noto_serif_sc", "msyh", "msyhbd", "simhei"}
)


@lru_cache(maxsize=1)
def load_media_font_catalog() -> dict[str, Any]:
    bootstrap_media_font_catalog()
    path = media_fonts_catalog_path()
    with open(path, "r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise ValueError("media_fonts.yaml must be a mapping")
    return loaded


def _font_index() -> dict[str, dict[str, Any]]:
    catalog = load_media_font_catalog()
    index: dict[str, dict[str, Any]] = {}
    for item in catalog.get("fonts") or []:
        if isinstance(item, dict) and item.get("id"):
            index[str(item["id"])] = item
    return index


def _preset_index() -> dict[str, dict[str, Any]]:
    catalog = load_media_font_catalog()
    index: dict[str, dict[str, Any]] = {}
    for item in catalog.get("presets") or []:
        if isinstance(item, dict) and item.get("id"):
            index[str(item["id"])] = item
    return index


def default_font_id(role: str) -> str:
    catalog = load_media_font_catalog()
    defaults = catalog.get("defaults") or {}
    key = f"{role}_font_id"
    value = str(defaults.get(key) or "").strip()
    if value:
        return value
    fallbacks = {
        "title": "noto_sans_sc_bold",
        "subtitle": "noto_sans_sc_bold",
        "summary": "noto_sans_sc",
    }
    return fallbacks.get(role, "noto_sans_sc")


def get_media_font(font_id: str | None) -> dict[str, Any] | None:
    fid = str(font_id or "").strip()
    if not fid:
        return None
    return _font_index().get(fid)


def get_font_preset(preset_id: str | None) -> dict[str, Any] | None:
    pid = str(preset_id or "").strip()
    if not pid:
        return None
    return _preset_index().get(pid)


def resolve_font_id(font_id: str | None, *, role: str) -> str:
    fid = str(font_id or "").strip()
    if fid and get_media_font(fid):
        return fid
    return default_font_id(role)


def resolve_typography_fonts(typography: dict[str, Any] | None) -> dict[str, Any]:
    """Merge font_preset into missing *_font_id keys."""
    typo = dict(typography or {})
    preset = get_font_preset(typo.get("font_preset"))
    if preset:
        for role in ("title", "subtitle", "summary"):
            key = f"{role}_font_id"
            if not str(typo.get(key) or "").strip() and preset.get(key):
                typo[key] = preset[key]
    return typo


_EXTRA_FONT_KEYS = ("cover_font_id", "label_font_id")


def collect_typography_font_ids(typography: dict[str, Any] | None) -> list[str]:
    typo = resolve_typography_fonts(typography)
    seen: set[str] = set()
    ordered: list[str] = []
    for key in ("title_font_id", "subtitle_font_id", "summary_font_id"):
        fid = str(typo.get(key) or "").strip()
        if not fid:
            fid = resolve_font_id(None, role=key.replace("_font_id", ""))
        if fid not in seen:
            seen.add(fid)
            ordered.append(fid)
    for key in _EXTRA_FONT_KEYS:
        fid = str(typo.get(key) or "").strip()
        if fid and get_media_font(fid) and fid not in seen:
            seen.add(fid)
            ordered.append(fid)
    return ordered


def _find_system_font_path(names: list[str]) -> Path | None:
    import os

    windir = os.environ.get("WINDIR", "C:/Windows")
    bases = [
        Config.ROOT_DIR,
        MEDIA_FONT_DIR,
        Path(windir) / "Fonts",
        Path("/usr/share/fonts/truetype/wqy"),
        Path("/usr/share/fonts/opentype/noto"),
    ]
    for name in names:
        for base in bases:
            candidate = base / name
            if candidate.is_file():
                return candidate.resolve()
    return None


def resolve_bundled_font_path(spec: dict[str, Any]) -> Path | None:
    for rel in spec.get("bundled_files") or []:
        path = (Config.ROOT_DIR / str(rel)).resolve()
        if path.is_file():
            return path
    return None


def _remotion_family_name(spec: dict[str, Any], source: Path) -> str:
    remotion = spec.get("remotion") or {}
    explicit = str(remotion.get("family") or "").strip()
    if explicit:
        return explicit
    try:
        from utils.subtitle_fonts import font_family_name_from_file

        return font_family_name_from_file(source)
    except Exception:
        return f"AINewsFont-{spec.get('id', 'custom')}"


def font_entry_available(spec: dict[str, Any]) -> bool:
    fid = str(spec.get("id") or "")
    bundled_list = spec.get("bundled_files") or []
    if bundled_list:
        return resolve_bundled_font_path(spec) is not None
    if spec.get("system_files"):
        found = _find_system_font_path([str(x) for x in spec.get("system_files") or []])
        return found is not None
    return fid in _BUILTIN_REMOTION_IDS


def resolve_python_font_path(font_id: str | None, *, role: str) -> str | None:
    """TTF/TTC path for PIL."""
    spec = get_media_font(resolve_font_id(font_id, role=role))
    if not spec:
        return None
    bundled = resolve_bundled_font_path(spec)
    if bundled:
        return str(bundled)
    system_files = spec.get("system_files") or []
    if system_files:
        found = _find_system_font_path([str(x) for x in system_files])
        if found:
            return str(found)
    return None


def remotion_font_style(font_id: str | None, *, role: str) -> dict[str, Any]:
    spec = get_media_font(resolve_font_id(font_id, role=role)) or {}
    remotion = spec.get("remotion") or {}
    family = str(remotion.get("family") or '"Noto Sans SC", sans-serif')
    weight = int(remotion.get("weight") or 400)
    return {"fontFamily": family, "fontWeight": weight}


def build_remotion_font_face(spec: dict[str, Any], source: Path, public_src: str) -> dict[str, Any]:
    remotion = spec.get("remotion") or {}
    return {
        "id": str(spec.get("id") or ""),
        "family": _remotion_family_name(spec, source),
        "src": public_src,
        "weight": int(remotion.get("weight") or 400),
        "style": str(remotion.get("style") or "normal"),
    }


def is_builtin_remotion_font_id(font_id: str) -> bool:
    return str(font_id or "") in _BUILTIN_REMOTION_IDS


def media_font_presets_for_api() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for pid, preset in sorted(_preset_index().items(), key=lambda kv: str(kv[1].get("label") or kv[0])):
        out.append(
            {
                "id": pid,
                "label": str(preset.get("label") or pid),
                "title_font_id": preset.get("title_font_id"),
                "subtitle_font_id": preset.get("subtitle_font_id"),
                "summary_font_id": preset.get("summary_font_id"),
            }
        )
    return out


def media_fonts_for_api() -> list[dict[str, Any]]:
    index = _font_index()
    out: list[dict[str, Any]] = []
    for fid, spec in index.items():
        roles = [str(r) for r in (spec.get("roles") or [])]
        out.append(
            {
                "id": fid,
                "label": str(spec.get("label") or fid),
                "license": str(spec.get("license") or ""),
                "roles": roles,
                "available": font_entry_available(spec),
                "bundled": bool(spec.get("bundled_files")),
            }
        )
    out.sort(key=lambda row: row["label"])
    return out
