"""Rule-based image relevance scoring for flash-news配图筛选."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

from src.utils.config import Config
from src.utils.paths import resolve_local_asset_path
from services.ingestion.image_scoring_presets import DIMENSION_KEYS, DIMENSION_LABELS
from services.ingestion.spread_eval.fuse import fuse_artifact
from services.ingestion.spread_eval.types import BLOCKED_ROLES, GeometryDigest

_CONFIG_PATH = Config.ROOT_DIR / "config" / "image_scoring.yaml"
_IMAGE_LOCAL_PATH = Config.CONFIG_DIR / "image_scoring.local.yaml"

VALID_GRADES = frozenset({"A", "B", "C", "D"})

_DIMENSION_KEYS = DIMENSION_KEYS
_ANIMATED_BONUS_REASONS = frozenset({"animated", "gif_boost"})
DEFAULT_GIF_BOOST_POINTS = 25.0


@dataclass
class ScorableImage:
    source_type: Literal["article_image", "story_asset"]
    source_id: str
    original_url: str
    local_path: str | None
    sort_order: int
    origin: str
    download_status: str


@dataclass
class PreFilterResult:
    skip: bool = False
    skip_vl: bool = False
    forced_grade: str | None = None
    forced_score: float | None = None
    base_penalties: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ImageScoreResult:
    source_type: str
    source_id: str
    original_url: str
    total: float
    grade: str
    rank: int = 0
    relevance_rank: int = 0
    sort_order: int = 0
    origin: str = "article_body"
    caption: str | None = None
    content_description: str | None = None
    verdict: str | None = None
    breakdown: dict[str, Any] | None = None
    local_path: str | None = None
    width: int = 0
    height: int = 0
    is_animated: bool = False

    def to_dict(self) -> dict[str, Any]:
        breakdown = self.breakdown or {}
        editorial = breakdown.get("editorial") or {}
        named = editorial.get("named_figure")
        spread = breakdown.get("spread_score")
        if spread is None:
            spread = self.total
        orientation = "square"
        if self.width > 0 and self.height > 0:
            ratio = self.width / self.height
            if ratio >= 1.25:
                orientation = "landscape"
            elif ratio <= 1.0:
                orientation = "portrait"
        animated = self.is_animated or bool(breakdown.get("is_animated"))
        figure_score = None
        if named not in (None, "", "n/a"):
            figure_score = 80
        return {
            "source_type": self.source_type,
            "source_id": self.source_id,
            "original_url": self.original_url,
            "local_path": self.local_path,
            "relevance_score": round(self.total, 1),
            "relevance_grade": self.grade,
            "relevance_rank": self.relevance_rank,
            "caption": self.caption,
            "content_description": self.content_description,
            "verdict": self.verdict,
            "breakdown": self.breakdown,
            "auto_selected": False,
            "spread_score": spread,
            "frame_verdict": breakdown.get("frame_verdict"),
            "intended_message": breakdown.get("intended_message"),
            "cover_fit_score": spread,
            "figure_prominence_score": figure_score,
            "flash_fit_score": spread,
            "orientation": orientation,
            "width": self.width or None,
            "height": self.height or None,
            "is_animated": animated,
        }


def load_image_scoring_config(path: Path | None = None) -> dict[str, Any]:
    if path is not None:
        if not path.exists():
            return {}
        with open(path, "r", encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}

    from services.ingestion.image_scoring_settings import load_merged_image_scoring_config

    return load_merged_image_scoring_config()


def grade_from_total(total: float, cfg: dict[str, Any] | None = None) -> str:
    active = cfg or load_image_scoring_config()
    thresholds = active.get("grades") or {}
    if total >= float(thresholds.get("A", 80)):
        return "A"
    if total >= float(thresholds.get("B", 60)):
        return "B"
    if total >= float(thresholds.get("C", 40)):
        return "C"
    return "D"


def _image_dimensions(local_file: Path | None) -> tuple[int, int]:
    if local_file is None or not local_file.exists():
        return 0, 0
    try:
        from PIL import Image

        with Image.open(local_file) as img:
            return img.size
    except Exception:
        return 0, 0


def is_animation_raster(local_file: Path | None) -> bool:
    """GIF 或多帧动画 WebP（适合短视频动效轨）。"""
    if local_file is None or not local_file.exists():
        return False
    suffix = local_file.suffix.lower()
    if suffix == ".gif":
        return True
    if suffix != ".webp":
        return False
    try:
        from PIL import Image

        with Image.open(local_file) as img:
            n_frames = int(getattr(img, "n_frames", 1) or 1)
            animated = bool(getattr(img, "is_animated", False))
            return animated and n_frames > 1
    except Exception:
        return False


def compute_media_bonuses(
    local_file: Path | None,
    *,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    cfg = config or load_image_scoring_config()
    if not is_animation_raster(local_file):
        return []
    bonus_cfg = cfg.get("bonuses") or {}
    suffix = local_file.suffix.lower() if local_file else ""
    if bool(cfg.get("prefer_gif_boost")) and suffix == ".gif":
        pts = float(bonus_cfg.get("gif_boost", DEFAULT_GIF_BOOST_POINTS))
        return [{"reason": "gif_boost", "points": pts, "signal": suffix}]
    pts = float(bonus_cfg.get("animated", 8))
    return [{"reason": "animated", "points": pts, "signal": suffix}]


def prefilter_image(
    image: ScorableImage,
    *,
    local_file: Path | None,
    config: dict[str, Any] | None = None,
) -> PreFilterResult:
    cfg = config or load_image_scoring_config()
    prefilter = cfg.get("prefilter") or {}

    if image.download_status != "ok":
        return PreFilterResult(skip=True)

    path = local_file
    if path is None and image.local_path:
        path = resolve_local_asset_path(image.local_path)
    if path is None or not path.exists():
        return PreFilterResult(skip=True)

    url_lower = image.original_url.lower()
    path_lower = str(path).lower()
    hints = prefilter.get("bad_url_hints") or []
    for hint in hints:
        token = str(hint).lower()
        if token in url_lower or token in path_lower:
            forced = float(prefilter.get("forced_d_score", 20))
            return PreFilterResult(
                skip_vl=True,
                forced_grade="D",
                forced_score=forced,
                base_penalties=[{"reason": "bad_url_hint", "points": 0, "signal": token}],
            )

    width, height = _image_dimensions(path)
    if width <= 0 or height <= 0:
        return PreFilterResult(skip=True)

    min_w = int(prefilter.get("min_width", 220))
    min_h = int(prefilter.get("min_height", 140))
    if width and height and (width < min_w or height < min_h):
        forced = float(prefilter.get("forced_d_score", 20))
        return PreFilterResult(
            skip_vl=True,
            forced_grade="D",
            forced_score=forced,
            base_penalties=[{"reason": "too_small", "points": 0, "signal": f"{width}x{height}"}],
        )

    penalties: list[dict[str, Any]] = []
    if width and height:
        ratio = width / max(height, 1)
        if ratio < 0.3 or ratio > 4.0:
            pts = int((cfg.get("penalties") or {}).get("extreme_aspect", 10))
            penalties.append({"reason": "extreme_aspect", "points": pts})

    if prefilter.get("watermark_detect") and path is not None:
        from services.image_watermark_detect import has_likely_watermark

        min_regions = int(prefilter.get("watermark_min_regions", 1))
        if has_likely_watermark(path, min_regions=min_regions):
            pts = int((cfg.get("penalties") or {}).get("watermark", 15))
            penalties.append({"reason": "watermark", "points": pts, "signal": "cv_detect"})

    return PreFilterResult(base_penalties=penalties)


def compute_orientation_adjustments(
    width: int,
    height: int,
    *,
    config: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (bonuses, penalties) for landscape/portrait preference."""
    cfg = config or load_image_scoring_config()
    if width <= 0 or height <= 0:
        return [], []

    orient = cfg.get("orientation") or {}
    ratio = width / max(height, 1)
    landscape_min = float(orient.get("landscape_min_ratio", 1.25))
    portrait_max = float(orient.get("portrait_max_ratio", 1.0))

    bonuses: list[dict[str, Any]] = []
    penalties: list[dict[str, Any]] = []
    bonus_cfg = cfg.get("bonuses") or {}
    penalty_cfg = cfg.get("penalties") or {}

    if ratio >= landscape_min:
        pts = float(bonus_cfg.get("landscape", 0))
        if pts:
            bonuses.append({"reason": "landscape", "points": pts, "signal": f"{width}x{height}"})
    elif ratio <= portrait_max:
        pts = float(penalty_cfg.get("portrait", 0))
        if pts:
            penalties.append({"reason": "portrait", "points": pts, "signal": f"{width}x{height}"})

    return bonuses, penalties


def _dimension_score(item: ImageScoreResult, key: str) -> float:
    editorial = (item.breakdown or {}).get("editorial") or {}
    if key in editorial and isinstance(editorial.get(key), dict):
        return float(editorial[key].get("score") or 0)
    dims = (item.breakdown or {}).get("dimensions") or {}
    dim = dims.get(key) or {}
    return float(dim.get("score") or 0)


def _verdict_priority(item: ImageScoreResult) -> int:
    verdict = str((item.breakdown or {}).get("frame_verdict") or "")
    return {"readable": 3, "fixable": 2, "weak_for_spread": 1}.get(verdict, 0)


def _landscape_priority(width: int, height: int) -> int:
    return 0


def _legacy_dimensions(
    vl_payload: dict[str, Any],
    editorial: dict[str, Any],
) -> dict[str, Any]:
    dims = dict(vl_payload.get("dimensions") or {})
    topic = editorial.get("topic_relevance")
    info = editorial.get("info_value") or editorial.get("information_value")
    compliance = editorial.get("compliance")
    if topic and "topic_relevance" not in dims:
        dims["topic_relevance"] = topic
    if info:
        dims.setdefault("info_value", info)
        dims.setdefault("information_value", info)
    if compliance and "compliance" not in dims:
        dims["compliance"] = compliance
    return dims


def compute_final_score(
    vl_payload: dict[str, Any],
    *,
    extra_penalties: list[dict[str, Any]] | None = None,
    extra_bonuses: list[dict[str, Any]] | None = None,
    width: int = 0,
    height: int = 0,
    config: dict[str, Any] | None = None,
    geometry: GeometryDigest | None = None,
) -> ImageScoreResult:
    cfg = config or load_image_scoring_config()
    geom = geometry or GeometryDigest(width=width, height=height)
    if width:
        geom.width = width
    if height:
        geom.height = height

    merged_payload = dict(vl_payload)
    if extra_penalties:
        merged_payload["penalties"] = list(vl_payload.get("penalties") or []) + list(extra_penalties)

    if vl_payload.get("reject"):
        forced = float((cfg.get("prefilter") or {}).get("forced_d_score", 20))
        breakdown = fuse_artifact(geom, merged_payload, cfg)
        dims = _legacy_dimensions(vl_payload, breakdown.get("editorial") or {})
        breakdown.update(
            {
                "reject": True,
                "reject_reason": vl_payload.get("reject_reason"),
                "editorial_grade": "D",
                "penalties": merged_payload.get("penalties") or [],
                "dimensions": dims,
            }
        )
        return ImageScoreResult(
            source_type="",
            source_id=str(vl_payload.get("source_id") or ""),
            original_url="",
            total=forced,
            grade="D",
            caption=vl_payload.get("caption") or breakdown.get("caption"),
            content_description=(
                vl_payload.get("content_description")
                or vl_payload.get("caption")
                or breakdown.get("content_description")
            ),
            verdict=vl_payload.get("verdict") or breakdown.get("verdict"),
            breakdown=breakdown,
            width=width,
            height=height,
        )

    artifact = fuse_artifact(geom, merged_payload, cfg)
    orient_bonuses, orient_penalties = compute_orientation_adjustments(
        width, height, config=cfg
    )
    all_bonuses: list[dict[str, Any]] = []
    bonus_total = 0.0
    for item in list(extra_bonuses or []) + orient_bonuses:
        pts = float(item.get("points") or 0)
        bonus_total += pts
        all_bonuses.append({**item, "points": pts})

    penalty_cfg = cfg.get("penalties") or {}
    recorded: list[dict[str, Any]] = []
    for item in list(merged_payload.get("penalties") or []) + orient_penalties:
        reason = str(item.get("reason") or "")
        points = item.get("points")
        if points is None and reason in penalty_cfg:
            points = penalty_cfg[reason]
        recorded.append({**item, "points": float(points or 0)})

    spread = max(0.0, min(100.0, float(artifact.get("spread_score") or 0) + bonus_total))
    role = str((artifact.get("editorial") or {}).get("image_role") or "")
    media_bonus = sum(
        float(item.get("points") or 0)
        for item in all_bonuses
        if str(item.get("reason") or "") in _ANIMATED_BONUS_REASONS
    )
    editorial_total = float(artifact.get("editorial_total") or 0)
    if media_bonus and role not in BLOCKED_ROLES:
        editorial_total = max(0.0, min(100.0, editorial_total + media_bonus))
        artifact["editorial_total"] = round(editorial_total, 1)
    grade = str(artifact.get("editorial_grade") or "D")
    if artifact.get("meaning_missing") and not vl_payload.get("reject"):
        grade = grade_from_total(spread, cfg)
        artifact["editorial_grade"] = grade
        artifact["editorial_unscored"] = True
    elif media_bonus and role not in BLOCKED_ROLES:
        grade = grade_from_total(editorial_total, cfg)
        artifact["editorial_grade"] = grade
    artifact.update(
        {
            "bonuses": all_bonuses,
            "penalties": recorded,
            "width": width,
            "height": height,
            "is_animated": any(b.get("reason") in _ANIMATED_BONUS_REASONS for b in all_bonuses),
            "spread_score": int(round(spread)),
            "dimensions": _legacy_dimensions(vl_payload, artifact.get("editorial") or {}),
        }
    )
    return ImageScoreResult(
        source_type="",
        source_id=str(vl_payload.get("source_id") or ""),
        original_url="",
        total=round(spread, 1),
        grade=grade,
        caption=vl_payload.get("caption"),
        content_description=vl_payload.get("content_description") or vl_payload.get("caption"),
        verdict=vl_payload.get("verdict") or artifact.get("verdict"),
        breakdown=artifact,
        width=width,
        height=height,
        is_animated=bool(artifact.get("is_animated")),
    )


def _grade_priority(grade: str) -> int:
    return {"A": 4, "B": 3, "C": 2, "D": 1}.get(grade, 0)


def _source_priority(source_type: str) -> int:
    return 2 if source_type == "article_image" else 1


def _origin_priority(origin: str) -> int:
    if origin == "cover":
        return 2
    if origin == "story_related":
        return 1
    return 0


def _is_animated_item(item: ImageScoreResult) -> bool:
    if item.is_animated:
        return True
    if (item.breakdown or {}).get("is_animated"):
        return True
    bonuses = (item.breakdown or {}).get("bonuses") or []
    return any(b.get("reason") in _ANIMATED_BONUS_REASONS for b in bonuses)


def rank_evaluations(items: list[ImageScoreResult]) -> list[ImageScoreResult]:
    ordered = sorted(
        items,
        key=lambda e: (
            -_grade_priority(e.grade),
            -_verdict_priority(e),
            -e.total,
            -int(_is_animated_item(e)),
            -_dimension_score(e, "topic_relevance"),
            -_source_priority(e.source_type),
            -_origin_priority(e.origin),
            e.sort_order,
        ),
    )
    for idx, item in enumerate(ordered, start=1):
        item.relevance_rank = idx
        item.rank = idx
    return ordered


def _grade_rank(grade: str) -> int:
    order = {"S": -1, "A": 0, "B": 1, "C": 2, "D": 3}
    return order.get(str(grade or "D").upper(), 9)


def _evaluation_is_rejected(item: ImageScoreResult) -> bool:
    breakdown = item.breakdown or {}
    if breakdown.get("reject"):
        return True
    role = str((breakdown.get("editorial") or {}).get("image_role") or "")
    if role in BLOCKED_ROLES:
        return True
    penalties = breakdown.get("penalties") or []
    for penalty in penalties:
        if str(penalty.get("reason") or "") == "bad_url_hint":
            return True
    return False


def is_weak_for_spread(item: ImageScoreResult | dict[str, Any]) -> bool:
    if isinstance(item, ImageScoreResult):
        breakdown = item.breakdown or {}
    else:
        breakdown = item.get("breakdown") or item.get("score_breakdown") or {}
    return str(breakdown.get("frame_verdict") or "") == "weak_for_spread"


def pick_auto_selected(
    evaluations: list[ImageScoreResult],
    *,
    config: dict[str, Any] | None = None,
) -> list[ImageScoreResult]:
    cfg = config or load_image_scoring_config()
    auto = cfg.get("auto_select") or {}
    max_count = int(auto.get("max_count", 4))
    min_count = int(auto.get("min_count", 3))
    preferred_count = int(auto.get("preferred_count", max_count))
    min_grade = str(auto.get("min_grade", "A"))
    fallback = str(auto.get("fallback_grade", "B"))
    supplement_grade = str(auto.get("supplement_grade", "D"))

    ranked = [item for item in rank_evaluations(list(evaluations)) if not _evaluation_is_rejected(item)]
    worst_preferred = max(_grade_rank(min_grade), _grade_rank(fallback))
    preferred = [
        item
        for item in ranked
        if _grade_rank(item.grade) <= worst_preferred and not is_weak_for_spread(item)
    ]
    picked = preferred[:max_count]

    if len(picked) >= min(preferred_count, max_count):
        return picked[:max_count]
    if len(picked) >= min_count:
        return picked

    picked_keys = {(item.source_type, item.source_id) for item in picked}
    worst_allowed = _grade_rank(supplement_grade)
    for item in ranked:
        key = (item.source_type, item.source_id)
        if key in picked_keys:
            continue
        if _grade_rank(item.grade) > worst_allowed:
            continue
        picked.append(item)
        picked_keys.add(key)
        if len(picked) >= min(min_count, max_count):
            break

    return picked[:max_count]
