"""OpenCV corner watermark detection facade."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np

from services.watermark_detect.config import load_watermark_detect_config
from services.watermark_remover.corner import build_mask, parse_corners
from services.watermark_remover.io_utils import read_image


@dataclass(frozen=True)
class DetectConfig:
    mode: Literal["smart", "rect"] = "smart"
    corners: tuple[str, ...] = (
        "top-left",
        "top-right",
        "bottom-left",
        "bottom-right",
    )
    width_ratio: float = 0.32
    height_ratio: float = 0.20
    padding_px: int = 6
    max_area_ratio: float = 0.20
    min_box_px: int = 8


def detect_config_from_dict(cfg: dict[str, Any] | None = None) -> DetectConfig:
    data = cfg or load_watermark_detect_config()
    corners_raw = str(data.get("corners") or "all")
    corners = tuple(parse_corners(corners_raw))
    mode = str(data.get("mode") or "smart")
    if mode not in ("smart", "rect"):
        mode = "smart"
    return DetectConfig(
        mode=mode,
        corners=corners,
        width_ratio=float(data.get("width_ratio") or 0.32),
        height_ratio=float(data.get("height_ratio") or 0.20),
        padding_px=int(data.get("padding_px") or 6),
    )


def build_mask_from_bgr(
    image_bgr: np.ndarray,
    config: DetectConfig | None = None,
) -> tuple[np.ndarray, list[dict]]:
    cfg = config or detect_config_from_dict()
    mask, report = build_mask(
        image_bgr,
        list(cfg.corners),
        cfg.mode,
        cfg.width_ratio,
        cfg.height_ratio,
        cfg.padding_px,
    )
    return mask, report


def mask_to_regions(
    mask: np.ndarray,
    *,
    max_area_ratio: float = 0.20,
    min_box_px: int = 8,
) -> list[dict[str, int]]:
    height, width = mask.shape[:2]
    full_area = height * width
    binary = np.where(mask > 0, 255, 0).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    regions: list[dict[str, int]] = []
    for index in range(1, count):
        x = int(stats[index, cv2.CC_STAT_LEFT])
        y = int(stats[index, cv2.CC_STAT_TOP])
        w = int(stats[index, cv2.CC_STAT_WIDTH])
        h = int(stats[index, cv2.CC_STAT_HEIGHT])
        if w < min_box_px or h < min_box_px:
            continue
        if (w * h) > full_area * max_area_ratio:
            continue
        regions.append({"x": x, "y": y, "width": w, "height": h})
    return regions


def detect_watermark_regions(
    image_path: Path | str,
    *,
    config: DetectConfig | None = None,
) -> list[dict[str, int]]:
    path = Path(image_path)
    if not path.is_file():
        return []
    try:
        bgr, _alpha = read_image(path)
    except (OSError, ValueError):
        return []
    cfg = config or detect_config_from_dict()
    mask, report = build_mask_from_bgr(bgr, cfg)
    if not any(item.get("pixels", 0) > 0 for item in report):
        return []
    return mask_to_regions(
        mask,
        max_area_ratio=cfg.max_area_ratio,
        min_box_px=cfg.min_box_px,
    )


def detection_payload_for_clean(
    image_path: Path,
    *,
    config: DetectConfig | None = None,
) -> dict[str, Any]:
    """VL-shaped payload with normalized 0–1 regions for project_regions."""
    path = Path(image_path)
    cfg = config or detect_config_from_dict()
    try:
        bgr, _ = read_image(path)
    except (OSError, ValueError):
        return {"has_watermark": False, "regions": []}
    height, width = bgr.shape[:2]
    mask, report = build_mask_from_bgr(bgr, cfg)
    if not any(item.get("pixels", 0) > 0 for item in report):
        return {"has_watermark": False, "regions": []}
    pixel_regions = mask_to_regions(
        mask,
        max_area_ratio=cfg.max_area_ratio,
        min_box_px=cfg.min_box_px,
    )
    if not pixel_regions:
        return {"has_watermark": False, "regions": []}
    normalized = []
    for item in pixel_regions:
        normalized.append(
            {
                "x": item["x"] / width,
                "y": item["y"] / height,
                "width": item["width"] / width,
                "height": item["height"] / height,
                "kind": "corner_opencv",
            }
        )
    return {"has_watermark": True, "regions": normalized}


def opencv_model_id(config: DetectConfig | None = None) -> str:
    cfg = config or detect_config_from_dict()
    corners = ",".join(cfg.corners)
    return f"opencv_{cfg.mode}:{corners}:{cfg.width_ratio}x{cfg.height_ratio}:v1"
