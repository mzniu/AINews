"""Project source geometry into social / chronicle aspect frames."""
from __future__ import annotations

from typing import Any

from services.ingestion.spread_eval.types import Box

SOCIAL_SAFE: dict[str, dict[str, float]] = {
    "1:1": {"inset": 0.06},
    "4:5": {"top": 0.08},
    "9:16": {"top": 0.11, "bottom": 0.20},
    "16:9": {"left": 0.08, "right": 0.08, "must_keep_center": 0.50},
}

CHRONICLE_9_16: dict[str, Any] = {
    "title_top": 0.00,
    "title_bottom": 0.12,
    "card": {"left": 0.08, "right": 0.92, "top": 0.32, "bottom": 0.68},
    "summary_top": 0.75,
    "footer_top": 0.85,
}

ASPECT_RATIOS = {
    "1:1": 1.0,
    "4:5": 4 / 5,
    "9:16": 9 / 16,
    "16:9": 16 / 9,
}


def _aspect_ratio(aspect: str) -> float:
    return float(ASPECT_RATIOS.get(aspect) or 1.0)


def project_box(
    box: Box,
    *,
    src_w: int,
    src_h: int,
    aspect: str,
    mode: str,
) -> Box:
    src_ratio = (src_w / src_h) if src_w > 0 and src_h > 0 else 1.0
    target = _aspect_ratio(aspect)
    if mode == "letterbox":
        return _project_letterbox(box, src_ratio, target)
    return _project_center_crop(box, src_ratio, target)


def _project_center_crop(box: Box, src_ratio: float, target: float) -> Box:
    if src_ratio >= target:
        crop_w = target / src_ratio
        crop_h = 1.0
        x0 = (1.0 - crop_w) / 2.0
        y0 = 0.0
    else:
        crop_w = 1.0
        crop_h = src_ratio / target
        x0 = 0.0
        y0 = (1.0 - crop_h) / 2.0
    return Box(
        x=(box.x - x0) / crop_w,
        y=(box.y - y0) / crop_h,
        w=box.w / crop_w,
        h=box.h / crop_h,
        score=box.score,
    )


def _project_letterbox(box: Box, src_ratio: float, target: float) -> Box:
    if src_ratio >= target:
        placed_w = 1.0
        placed_h = target / src_ratio
        x0 = 0.0
        y0 = (1.0 - placed_h) / 2.0
    else:
        placed_h = 1.0
        placed_w = src_ratio / target
        x0 = (1.0 - placed_w) / 2.0
        y0 = 0.0
    return Box(
        x=x0 + box.x * placed_w,
        y=y0 + box.y * placed_h,
        w=box.w * placed_w,
        h=box.h * placed_h,
        score=box.score,
    )


def project_point(
    point: tuple[float, float],
    *,
    src_w: int,
    src_h: int,
    aspect: str,
    mode: str,
) -> tuple[float, float]:
    dummy = Box(x=point[0], y=point[1], w=0.0, h=0.0)
    mapped = project_box(dummy, src_w=src_w, src_h=src_h, aspect=aspect, mode=mode)
    return mapped.x, mapped.y


def letterbox_into_card(box: Box, *, src_w: int, src_h: int) -> Box:
    """Letterbox the source into the Chronicle hero card, coords on the 9:16 canvas."""
    card = CHRONICLE_9_16["card"]
    card_box = Box(
        x=float(card["left"]),
        y=float(card["top"]),
        w=float(card["right"]) - float(card["left"]),
        h=float(card["bottom"]) - float(card["top"]),
    )
    src_ratio = (src_w / src_h) if src_w > 0 and src_h > 0 else 1.0
    card_ratio = card_box.w / max(card_box.h, 1e-6)
    placed = _project_letterbox(box, src_ratio, card_ratio)
    return Box(
        x=card_box.x + placed.x * card_box.w,
        y=card_box.y + placed.y * card_box.h,
        w=placed.w * card_box.w,
        h=placed.h * card_box.h,
        score=box.score,
    )


def _overlap_ratio(box: Box, region: Box) -> float:
    x0 = max(box.x, region.x)
    y0 = max(box.y, region.y)
    x1 = min(box.x + box.w, region.x + region.w)
    y1 = min(box.y + box.h, region.y + region.h)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    return inter / max(box.area, 1e-6)


def subject_in_risk_zone(box: Box, aspect: str, slot: str) -> bool:
    if slot == "chronicle" and aspect == "9:16":
        title = Box(0.0, 0.0, 1.0, float(CHRONICLE_9_16["title_bottom"]))
        summary = Box(0.0, float(CHRONICLE_9_16["summary_top"]), 1.0, 1.0 - float(CHRONICLE_9_16["summary_top"]))
        card = CHRONICLE_9_16["card"]
        card_box = Box(
            float(card["left"]),
            float(card["top"]),
            float(card["right"]) - float(card["left"]),
            float(card["bottom"]) - float(card["top"]),
        )
        if _overlap_ratio(box, title) >= 0.18 or _overlap_ratio(box, summary) >= 0.18:
            return True
        return _overlap_ratio(box, card_box) < 0.55

    rules = SOCIAL_SAFE.get(aspect) or {}
    if "inset" in rules:
        inset = float(rules["inset"])
        return (
            box.x < inset
            or box.y < inset
            or box.x + box.w > 1 - inset
            or box.y + box.h > 1 - inset
        )
    if aspect == "4:5":
        return box.y < float(rules.get("top", 0.08))
    if aspect == "9:16":
        return box.y < float(rules.get("top", 0.11)) or (box.y + box.h) > 1 - float(rules.get("bottom", 0.20))
    if aspect == "16:9":
        left = float(rules.get("left", 0.08))
        right = float(rules.get("right", 0.08))
        keep = float(rules.get("must_keep_center", 0.50))
        center = Box((1 - keep) / 2.0, 0.0, keep, 1.0)
        if _overlap_ratio(box, center) < 0.45:
            return True
        return box.x < left or (box.x + box.w) > 1 - right
    return False


def scale_score(box: Box | None, thumb_visibility: float) -> float:
    if box is None:
        return max(0.0, min(100.0, float(thumb_visibility) * 0.7))
    area_score = max(0.0, min(100.0, box.area * 220.0))
    return max(0.0, min(100.0, area_score * 0.65 + float(thumb_visibility) * 0.35))


def safe_zone_score(in_risk: bool, box: Box | None) -> float:
    if box is None:
        return 55.0
    return 28.0 if in_risk else 82.0


def edge_risk_if_zoom(edge_energy: dict[str, float] | None) -> bool:
    energy = edge_energy or {}
    return any(float(energy.get(side) or 0) > 0.45 for side in ("top", "bottom", "left", "right"))
