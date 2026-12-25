"""Watermark region detection (OpenCV corner smart + merge helper)."""
from __future__ import annotations

from pathlib import Path

from services.watermark_detect import detect_watermark_regions as _detect_regions_cv


def merge_regions(regions: list[dict[str, int]]) -> list[dict[str, int]]:
    """合并重叠的水印区域。"""
    if not regions:
        return []

    merged = [region.copy() for region in regions]
    i = 0
    while i < len(merged):
        j = i + 1
        while j < len(merged):
            r1, r2 = merged[i], merged[j]
            if (
                r1["x"] < r2["x"] + r2["width"]
                and r1["x"] + r1["width"] > r2["x"]
                and r1["y"] < r2["y"] + r2["height"]
                and r1["y"] + r1["height"] > r2["y"]
            ):
                x1 = min(r1["x"], r2["x"])
                y1 = min(r1["y"], r2["y"])
                x2 = max(r1["x"] + r1["width"], r2["x"] + r2["width"])
                y2 = max(r1["y"] + r1["height"], r2["y"] + r2["height"])
                merged[i] = {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}
                merged.pop(j)
                j = i + 1
            else:
                j += 1
        i += 1
    return merged


def detect_watermark_regions_with_options(
    image_path: Path | str,
    *,
    mode: str = "smart",
    corners: str = "bottom-right",
    force_corner: bool = False,
    width_ratio: float | None = None,
    height_ratio: float | None = None,
    padding_px: int | None = None,
) -> list[dict[str, int]]:
    from services.watermark_detect import DetectConfig, parse_corners

    corner_list = tuple(parse_corners(corners))
    effective_mode = "rect" if force_corner else mode
    if effective_mode not in ("smart", "rect"):
        effective_mode = "smart"
    cfg = DetectConfig(
        mode=effective_mode,
        corners=corner_list,
        width_ratio=width_ratio if width_ratio is not None else 0.32,
        height_ratio=height_ratio if height_ratio is not None else 0.20,
        padding_px=padding_px if padding_px is not None else 6,
    )
    return merge_regions(_detect_regions_cv(image_path, config=cfg))


def detect_watermark_regions(image_path: Path | str) -> list[dict[str, int]]:
    """检测图片中可能的水印区域，失败时返回空列表。"""
    return merge_regions(_detect_regions_cv(image_path))


def has_likely_watermark(
    image_path: Path | str,
    *,
    min_regions: int = 1,
) -> bool:
    return len(detect_watermark_regions(image_path)) >= min_regions
