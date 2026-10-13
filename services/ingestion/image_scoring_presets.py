"""Image scoring presets and weight helpers for配图相关度评估."""
from __future__ import annotations

from typing import Any

EDITORIAL_KEYS: tuple[str, ...] = ("topic_relevance", "info_value", "compliance")
SPREAD_KEYS: tuple[str, ...] = ("focus", "scale", "safe_zone", "contrast", "narrative", "density")

# 旧设置页仍可能提交这 7 键；多余维已并入传播层。
DIMENSION_KEYS: tuple[str, ...] = (
    "topic_relevance",
    "info_value",
    "visual_quality",
    "flash_fit",
    "cover_fit",
    "figure_prominence",
    "compliance",
)

DIMENSION_LABELS: dict[str, str] = {
    "topic_relevance": "主题相关度",
    "info_value": "信息价值",
    "visual_quality": "画质可用性（已并入传播层，不进主分）",
    "flash_fit": "短视频主画面（已并入传播层）",
    "cover_fit": "封面适配度（已并入 9:16 传播分）",
    "figure_prominence": "人物突出度（仅当稿件有可指认人物）",
    "compliance": "合规安全",
}

DEFAULT_EDITORIAL_WEIGHTS: dict[str, float] = {
    "topic_relevance": 0.55,
    "info_value": 0.30,
    "compliance": 0.15,
}

DEFAULT_SPREAD_WEIGHTS: dict[str, float] = {
    "focus": 0.25,
    "scale": 0.20,
    "safe_zone": 0.20,
    "contrast": 0.15,
    "narrative": 0.12,
    "density": 0.08,
}

DEFAULT_WEIGHTS: dict[str, float] = {
    "topic_relevance": 0.55,
    "info_value": 0.30,
    "visual_quality": 0.0,
    "flash_fit": 0.0,
    "cover_fit": 0.0,
    "figure_prominence": 0.0,
    "compliance": 0.15,
}

DEFAULT_GRADES: dict[str, float] = {"A": 80, "B": 60, "C": 40}

DIMENSION_HINTS: dict[str, str] = {
    "topic_relevance": "图中主体/场景与文章标题、摘要、关键词的匹配程度",
    "info_value": "产品截图、数据图表、现场图优于纯装饰图",
    "visual_quality": "不再单独计分，清晰度只作附加检查",
    "flash_fit": "由四画幅可读性与传播分替代",
    "cover_fit": "封面与成片共用 9:16 Chronicle 传播分",
    "figure_prominence": "仅当标题/摘要出现可指认人物时参考，无人物不扣分",
    "compliance": "广告条、纯 logo 等风险；水印不在评分阶段扣分",
}

EDITORIAL_HINTS: dict[str, str] = {
    "topic_relevance": "图是否在讲这篇稿的核心事实/产品/事件",
    "info_value": "现场/产品/数据优于纯气氛",
    "compliance": "广告条、纯 logo、明显违规",
}

SPREAD_HINTS: dict[str, str] = {
    "focus": "滑过时眼睛该停在哪，是否只有一个答案",
    "scale": "该画幅缩略尺寸下主体还在不在",
    "safe_zone": "关键信息会不会被平台 UI / 成片字幕切掉",
    "contrast": "缩小后主体和背景还分不分得清",
    "narrative": "要说的那一句话，零件是否都在框内",
    "density": "太空（没钩子）还是太满（一眼读不完）",
}

IMAGE_SCORING_PRESETS: dict[str, dict[str, Any]] = {
    "short_video_clip": {
        "label": "短视频主画面（默认）",
        "description": "选题守门 + 9:16 成片可读性，适合 8–12 秒快讯短片",
        "editorial_weights": dict(DEFAULT_EDITORIAL_WEIGHTS),
        "spread_weights": dict(DEFAULT_SPREAD_WEIGHTS),
        "weights": dict(DEFAULT_WEIGHTS),
        "grades": dict(DEFAULT_GRADES),
        "named_figure_bonus": 0,
    },
    "topic_first": {
        "label": "主题优先",
        "description": "强化与文章主题的匹配，适合强叙事、单事件报道",
        "editorial_weights": {
            "topic_relevance": 0.70,
            "info_value": 0.20,
            "compliance": 0.10,
        },
        "spread_weights": dict(DEFAULT_SPREAD_WEIGHTS),
        "grades": dict(DEFAULT_GRADES),
        "named_figure_bonus": 0,
    },
    "visual_quality_first": {
        "label": "传播可读优先",
        "description": "选题均衡，更看重成片框里能不能一眼读懂",
        "editorial_weights": {
            "topic_relevance": 0.45,
            "info_value": 0.35,
            "compliance": 0.20,
        },
        "spread_weights": {
            "focus": 0.22,
            "scale": 0.22,
            "safe_zone": 0.18,
            "contrast": 0.18,
            "narrative": 0.12,
            "density": 0.08,
        },
        "grades": {"A": 78, "B": 58, "C": 38},
        "named_figure_bonus": 0,
    },
    "figure_focus": {
        "label": "人物出镜向",
        "description": "稿件出现可指认人物时加选题分；无人物不扣",
        "editorial_weights": {
            "topic_relevance": 0.50,
            "info_value": 0.30,
            "compliance": 0.20,
        },
        "spread_weights": dict(DEFAULT_SPREAD_WEIGHTS),
        "grades": dict(DEFAULT_GRADES),
        "named_figure_bonus": 8,
    },
    "compliance_strict": {
        "label": "合规严控",
        "description": "提高合规权重，适合对广告/纯 logo 更敏感的账号",
        "editorial_weights": {
            "topic_relevance": 0.45,
            "info_value": 0.25,
            "compliance": 0.30,
        },
        "spread_weights": dict(DEFAULT_SPREAD_WEIGHTS),
        "grades": {"A": 82, "B": 62, "C": 42},
        "named_figure_bonus": 0,
    },
    "balanced": {
        "label": "均衡探索",
        "description": "选题三键接近均等，传播层用默认可读性权重",
        "editorial_weights": {key: round(1.0 / len(EDITORIAL_KEYS), 4) for key in EDITORIAL_KEYS},
        "spread_weights": dict(DEFAULT_SPREAD_WEIGHTS),
        "grades": dict(DEFAULT_GRADES),
        "named_figure_bonus": 0,
    },
}


def _legacy_weights_from_editorial(editorial: dict[str, float]) -> dict[str, float]:
    out = {key: 0.0 for key in DIMENSION_KEYS}
    out.update({key: float(editorial.get(key, 0.0)) for key in EDITORIAL_KEYS})
    return out


def dimension_catalog() -> list[dict[str, str]]:
    return [
        {
            "key": key,
            "label": DIMENSION_LABELS[key],
            "hint": DIMENSION_HINTS.get(key, ""),
            "retired": key not in EDITORIAL_KEYS,
        }
        for key in DIMENSION_KEYS
    ]


def editorial_catalog() -> list[dict[str, str]]:
    labels = {"topic_relevance": "主题相关度", "info_value": "信息价值", "compliance": "合规安全"}
    return [
        {"key": key, "label": labels[key], "hint": EDITORIAL_HINTS[key]}
        for key in EDITORIAL_KEYS
    ]


def spread_catalog() -> list[dict[str, str]]:
    labels = {
        "focus": "焦点唯一性",
        "scale": "主体占比",
        "safe_zone": "安全区",
        "contrast": "色块对比",
        "narrative": "叙事完整",
        "density": "信息密度",
    }
    return [{"key": key, "label": labels[key], "hint": SPREAD_HINTS[key]} for key in SPREAD_KEYS]


def preset_catalog() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for preset_id, preset in IMAGE_SCORING_PRESETS.items():
        editorial = dict(preset.get("editorial_weights") or DEFAULT_EDITORIAL_WEIGHTS)
        items.append(
            {
                "id": preset_id,
                "label": preset["label"],
                "description": preset["description"],
                "editorial_weights": editorial,
                "spread_weights": dict(preset.get("spread_weights") or DEFAULT_SPREAD_WEIGHTS),
                "weights": dict(preset.get("weights") or _legacy_weights_from_editorial(editorial)),
                "grades": dict(preset.get("grades") or DEFAULT_GRADES),
                "named_figure_bonus": int(preset.get("named_figure_bonus") or 0),
            }
        )
    return items


def _weights_close(left: dict[str, float], right: dict[str, float], keys: tuple[str, ...], tol: float = 0.008) -> bool:
    for key in keys:
        if abs(float(left.get(key, 0.0)) - float(right.get(key, 0.0))) > tol:
            return False
    return True


def detect_preset_id(weights: dict[str, Any]) -> str:
    editorial = normalize_editorial_weights(weights, strict=False)
    for preset_id, preset in IMAGE_SCORING_PRESETS.items():
        if _weights_close(editorial, preset.get("editorial_weights") or {}, EDITORIAL_KEYS):
            return preset_id
    return "custom"


def _normalize_group(weights: dict[str, Any], keys: tuple[str, ...], *, strict: bool) -> dict[str, float]:
    cleaned: dict[str, float] = {}
    for key in keys:
        if key not in weights:
            if strict:
                raise ValueError(f"缺少维度权重: {key}")
            cleaned[key] = 0.0
            continue
        value = float(weights[key])
        if value < 0:
            raise ValueError(f"维度 {key} 权重不能为负")
        cleaned[key] = value
    total = sum(cleaned.values())
    if total <= 0:
        raise ValueError("权重总和必须大于 0")
    return {key: round(cleaned[key] / total, 4) for key in keys}


def normalize_editorial_weights(weights: dict[str, Any], *, strict: bool = True) -> dict[str, float]:
    source = dict(weights)
    if any(key in source for key in EDITORIAL_KEYS):
        return _normalize_group(source, EDITORIAL_KEYS, strict=strict)
    return _normalize_group(source, EDITORIAL_KEYS, strict=False)


def normalize_spread_weights(weights: dict[str, Any], *, strict: bool = True) -> dict[str, float]:
    return _normalize_group(weights, SPREAD_KEYS, strict=strict)


def normalize_weights(weights: dict[str, Any], *, strict: bool = True) -> dict[str, float]:
    """Accept old 7-key payloads; persist as editorial + zeroed retired keys."""
    editorial = normalize_editorial_weights(weights, strict=False if not strict else False)
    if strict and not any(key in weights for key in EDITORIAL_KEYS):
        raise ValueError("缺少选题层权重")
    return _legacy_weights_from_editorial(editorial)


def validate_grades(grades: dict[str, Any]) -> dict[str, float]:
    ordered = ["A", "B", "C"]
    cleaned: dict[str, float] = {}
    previous = 100.0
    for key in ordered:
        if key not in grades:
            raise ValueError(f"缺少等级分数线: {key}")
        value = float(grades[key])
        if value <= 0 or value >= previous:
            raise ValueError("等级分数线必须满足 A > B > C > 0")
        cleaned[key] = value
        previous = value
    return cleaned


def merge_weights_from_config(cfg: dict[str, Any]) -> dict[str, float]:
    raw = cfg.get("editorial_weights") or cfg.get("weights") or {}
    if not raw:
        return dict(DEFAULT_WEIGHTS)
    editorial = normalize_editorial_weights(raw, strict=False)
    return _legacy_weights_from_editorial(editorial)


def merge_editorial_from_config(cfg: dict[str, Any]) -> dict[str, float]:
    raw = cfg.get("editorial_weights") or cfg.get("weights") or {}
    if not raw:
        return dict(DEFAULT_EDITORIAL_WEIGHTS)
    return normalize_editorial_weights(raw, strict=False)


def merge_spread_from_config(cfg: dict[str, Any]) -> dict[str, float]:
    raw = cfg.get("spread_weights") or {}
    if not raw:
        return dict(DEFAULT_SPREAD_WEIGHTS)
    return normalize_spread_weights(raw, strict=False)


def merge_grades_from_config(cfg: dict[str, Any]) -> dict[str, float]:
    raw = cfg.get("grades") or {}
    if not raw:
        return dict(DEFAULT_GRADES)
    return validate_grades(
        {
            "A": float(raw.get("A", DEFAULT_GRADES["A"])),
            "B": float(raw.get("B", DEFAULT_GRADES["B"])),
            "C": float(raw.get("C", DEFAULT_GRADES["C"])),
        }
    )
