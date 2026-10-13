"""Detect watermarks that sit in image corners and build an inpaint mask."""

from __future__ import annotations

import cv2
import numpy as np

CORNER_NAMES = ("top-left", "top-right", "bottom-left", "bottom-right")


def parse_corners(value: str) -> list[str]:
    text = value.strip().lower().replace(" ", "")
    if text in {"all", "*"}:
        return list(CORNER_NAMES)
    names = [part for part in text.split(",") if part]
    unknown = [name for name in names if name not in CORNER_NAMES]
    if not names or unknown:
        allowed = ", ".join(CORNER_NAMES)
        raise ValueError(f"未知边角: {', '.join(unknown) or value}。可选: all, {allowed}")
    return [name for name in CORNER_NAMES if name in names]


def corner_box(
    width: int,
    height: int,
    corner: str,
    width_ratio: float,
    height_ratio: float,
) -> tuple[int, int, int, int]:
    box_w = min(width, max(8, int(round(width * width_ratio))))
    box_h = min(height, max(8, int(round(height * height_ratio))))
    if corner == "top-left":
        return 0, 0, box_w, box_h
    if corner == "top-right":
        return width - box_w, 0, width, box_h
    if corner == "bottom-left":
        return 0, height - box_h, box_w, height
    if corner == "bottom-right":
        return width - box_w, height - box_h, width, height
    raise ValueError(f"未知边角: {corner}")


def _odd_kernel(size: int, limit: int) -> int:
    size = max(3, size)
    if limit > 3:
        size = min(size, limit if limit % 2 == 1 else limit - 1)
    if size % 2 == 0:
        size += 1
    return size


def _structure_response(gray: np.ndarray) -> np.ndarray:
    short = min(gray.shape[:2])
    responses = []
    for fraction in (0.18, 0.40):
        kernel_size = _odd_kernel(int(short * fraction), short)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_size, kernel_size))
        bright = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
        dark = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)
        responses.append(cv2.max(bright, dark))
    return np.maximum(responses[0], responses[1])


def _binarize_response(response: np.ndarray) -> np.ndarray:
    peak = float(response.max())
    if peak < 16:
        return np.zeros(response.shape, dtype=np.uint8)
    threshold = max(14.0, float(np.percentile(response, 99)) * 0.42)
    mask = np.zeros(response.shape, dtype=np.uint8)
    mask[response >= threshold] = 255
    close = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, close, iterations=2)
    return mask


def _keep_watermark_components(mask: np.ndarray) -> np.ndarray:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if count <= 1:
        return mask

    height, width = mask.shape
    roi_area = height * width
    kept = np.zeros_like(mask)
    boxes: list[tuple[int, int, int, int]] = []

    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        comp_w = int(stats[index, cv2.CC_STAT_WIDTH])
        comp_h = int(stats[index, cv2.CC_STAT_HEIGHT])
        x = int(stats[index, cv2.CC_STAT_LEFT])
        y = int(stats[index, cv2.CC_STAT_TOP])
        if area < 24:
            continue
        if area > roi_area * 0.55:
            continue
        if comp_w > width * 0.98 and comp_h > height * 0.98:
            continue
        kept[labels == index] = 255
        boxes.append((x, y, x + comp_w, y + comp_h))

    if not boxes:
        return np.zeros_like(mask)

    xs1, ys1, xs2, ys2 = zip(*boxes)
    union_w = max(xs2) - min(xs1)
    union_h = max(ys2) - min(ys1)
    union_area = union_w * union_h
    stroke_area = int(np.count_nonzero(kept))

    if union_area > roi_area * 0.72 and stroke_area > roi_area * 0.08:
        return np.zeros_like(mask)
    if stroke_area < 24:
        return np.zeros_like(mask)
    return kept


def _runs(indices: np.ndarray) -> list[np.ndarray]:
    if indices.size == 0:
        return []
    splits = np.where(np.diff(indices) > 1)[0] + 1
    return list(np.split(indices, splits))


def _grow_span(counts: np.ndarray, start: int, end: int, minimum: int) -> tuple[int, int]:
    while start > 0 and counts[start - 1] >= minimum:
        start -= 1
    while end < counts.size and counts[end] >= minimum:
        end += 1
    return start, end


def _expand_to_band(mask: np.ndarray, padding: int) -> np.ndarray:
    row_counts = np.count_nonzero(mask, axis=1)
    peak = int(row_counts.max()) if row_counts.size else 0
    if peak < 10:
        return np.zeros_like(mask)

    row_hits = np.flatnonzero(row_counts >= max(10, int(0.40 * peak)))
    expanded = np.zeros_like(mask)
    height, width = mask.shape
    roi_area = height * width

    for row_run in _runs(row_hits):
        if row_run.size < 8:
            continue
        y1, y2 = _grow_span(
            row_counts,
            int(row_run[0]),
            int(row_run[-1]) + 1,
            max(12, int(0.12 * peak)),
        )
        col_counts = np.count_nonzero(mask[y1:y2], axis=0)
        col_peak = int(col_counts.max()) if col_counts.size else 0
        if col_peak < 4:
            continue
        col_hits = np.flatnonzero(col_counts >= max(4, int(0.35 * col_peak)))
        if not col_hits.size:
            continue
        col_run = max(_runs(col_hits), key=lambda item: item.size)
        if col_run.size < 8:
            continue
        x1, x2 = _grow_span(
            col_counts,
            int(col_run[0]),
            int(col_run[-1]) + 1,
            max(4, int(0.12 * col_peak)),
        )
        if (y2 - y1) > height * 0.9 and (x2 - x1) > width * 0.9:
            continue
        if (x2 - x1) * (y2 - y1) > roi_area * 0.6:
            continue

        yy1 = max(0, y1 - padding)
        xx1 = max(0, x1 - padding)
        yy2 = min(height, y2 + padding)
        xx2 = min(width, x2 + padding)
        expanded[yy1:yy2, xx1:xx2] = 255

    return expanded


def detect_roi_mask(roi_bgr: np.ndarray, padding: int) -> np.ndarray:
    gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
    response = _structure_response(gray)
    binary = _binarize_response(response)
    kept = _keep_watermark_components(binary)
    if not np.any(kept):
        return kept
    return _expand_to_band(kept, padding)


def build_mask(
    image_bgr: np.ndarray,
    corners: list[str],
    mode: str,
    width_ratio: float,
    height_ratio: float,
    padding: int,
) -> tuple[np.ndarray, list[dict]]:
    height, width = image_bgr.shape[:2]
    mask = np.zeros((height, width), dtype=np.uint8)
    report: list[dict] = []

    for corner in corners:
        x1, y1, x2, y2 = corner_box(width, height, corner, width_ratio, height_ratio)
        if mode == "rect":
            roi_mask = np.full((y2 - y1, x2 - x1), 255, dtype=np.uint8)
        else:
            roi_mask = detect_roi_mask(image_bgr[y1:y2, x1:x2], padding)
        pixels = int(np.count_nonzero(roi_mask))
        if pixels:
            mask[y1:y2, x1:x2] = cv2.bitwise_or(mask[y1:y2, x1:x2], roi_mask)
        report.append(
            {
                "corner": corner,
                "box": (x1, y1, x2, y2),
                "pixels": pixels,
            }
        )
    return mask, report
