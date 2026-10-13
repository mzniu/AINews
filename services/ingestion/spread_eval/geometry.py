"""Deterministic geometry digest from a still image."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from loguru import logger

from services.ingestion.spread_eval.types import Box, GeometryDigest


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def extract_geometry(path: Path) -> GeometryDigest:
    try:
        import cv2
    except ImportError:
        logger.warning("opencv 未安装，跳过几何摘要")
        return GeometryDigest()

    image = cv2.imread(str(path))
    if image is None:
        return GeometryDigest()

    src_h, src_w = image.shape[:2]
    max_edge = 640
    longest = max(src_w, src_h)
    scale = 1.0
    work = image
    if longest > max_edge:
        scale = max_edge / longest
        work = cv2.resize(image, (int(src_w * scale), int(src_h * scale)), interpolation=cv2.INTER_AREA)
    h, w = work.shape[:2]
    if w < 8 or h < 8:
        return GeometryDigest(width=src_w, height=src_h)

    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    lap = cv2.Laplacian(blur, cv2.CV_32F)
    energy = cv2.convertScaleAbs(lap)
    energy_f = energy.astype(np.float32)
    if float(energy_f.max()) > 0:
        saliency = energy_f / float(energy_f.max())
    else:
        saliency = np.zeros_like(energy_f)

    thresh_val = max(40.0, float(np.percentile(energy, 78)))
    _, mask = cv2.threshold(energy, thresh_val, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    boxes: list[Box] = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        area = bw * bh
        if area < (w * h) * 0.01:
            continue
        roi = saliency[y : y + bh, x : x + bw]
        score = float(roi.mean()) if roi.size else 0.0
        boxes.append(
            Box(
                x=_clamp01(x / w),
                y=_clamp01(y / h),
                w=_clamp01(bw / w),
                h=_clamp01(bh / h),
                score=score,
            )
        )
    boxes.sort(key=lambda item: item.area * (0.4 + item.score), reverse=True)

    primary = boxes[0] if boxes else None
    competing: list[Box] = []
    dual_peak = False
    if primary is not None:
        for extra in boxes[1:]:
            if extra.area < primary.area * 0.40:
                continue
            dist = ((extra.cx - primary.cx) ** 2 + (extra.cy - primary.cy) ** 2) ** 0.5
            if dist > 0.25:
                competing.append(extra)
        dual_peak = bool(competing)

    ys, xs = np.mgrid[0:h, 0:w]
    weight = saliency + 1e-6
    cx = float((xs * weight).sum() / weight.sum() / w)
    cy = float((ys * weight).sum() / weight.sum() / h)

    palette = _palette(work)
    band = 0.08
    top_h = max(1, int(h * band))
    side_w = max(1, int(w * band))
    edge_energy = {
        "top": float(saliency[:top_h, :].mean()),
        "bottom": float(saliency[h - top_h :, :].mean()),
        "left": float(saliency[:, :side_w].mean()),
        "right": float(saliency[:, w - side_w :].mean()),
    }

    contrast_score, thumb_visibility = _thumb_metrics(gray, primary)

    return GeometryDigest(
        width=src_w,
        height=src_h,
        primary_box=primary,
        competing_boxes=competing[:3],
        visual_center=(_clamp01(cx), _clamp01(cy)),
        palette=palette,
        edge_energy=edge_energy,
        thumb_visibility=thumb_visibility,
        contrast_score=contrast_score,
        dual_peak=dual_peak,
    )


def _palette(bgr, count: int = 5) -> list[str]:
    import cv2

    small = cv2.resize(bgr, (64, 64), interpolation=cv2.INTER_AREA)
    pixels = small.reshape(-1, 3).astype(np.float32)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1.0)
    _, _, centers = cv2.kmeans(pixels, count, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    colors: list[str] = []
    for b, g, r in centers:
        colors.append(f"#{int(r):02x}{int(g):02x}{int(b):02x}")
    return colors


def _thumb_metrics(gray, primary: Box | None) -> tuple[float, float]:
    import cv2

    h, w = gray.shape[:2]
    thumb_w = 160
    thumb_h = max(1, int(h * (thumb_w / max(w, 1))))
    thumb = cv2.resize(gray, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA)
    if primary is None:
        contrast = float(thumb.std())
        contrast_score = max(0.0, min(100.0, contrast * 2.0))
        return contrast_score, 35.0

    x0 = int(primary.x * thumb_w)
    y0 = int(primary.y * thumb_h)
    x1 = max(x0 + 1, int((primary.x + primary.w) * thumb_w))
    y1 = max(y0 + 1, int((primary.y + primary.h) * thumb_h))
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(thumb_w, x1), min(thumb_h, y1)
    inside = thumb[y0:y1, x0:x1]
    if inside.size == 0:
        return 50.0, float(max(0.0, min(100.0, primary.area * 140)))
    mask = np.ones_like(thumb, dtype=bool)
    mask[y0:y1, x0:x1] = False
    outside = thumb[mask]
    inner_mean = float(inside.mean())
    outer_mean = float(outside.mean()) if outside.size else inner_mean
    contrast_score = max(0.0, min(100.0, abs(inner_mean - outer_mean) * 1.15))
    visibility = max(0.0, min(100.0, primary.area * 90.0 + contrast_score * 0.35))
    return contrast_score, visibility
