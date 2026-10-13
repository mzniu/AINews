"""TDD tests for OpenCV corner watermark detection (services/watermark_detect)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from services.watermark_detect import (
    DetectConfig,
    build_mask_from_bgr,
    detect_watermark_regions,
    mask_to_regions,
    parse_corners,
)


def test_parse_corners_all():
    assert parse_corners("all") == [
        "top-left",
        "top-right",
        "bottom-left",
        "bottom-right",
    ]


def test_parse_corners_single():
    assert parse_corners("bottom-right") == ["bottom-right"]


@pytest.fixture
def plain_bgr():
    return np.full((600, 800, 3), 180, dtype=np.uint8)


@pytest.fixture
def corner_logo_bgr(plain_bgr):
    img = plain_bgr.copy()
    cv2.rectangle(img, (620, 540), (790, 585), (255, 255, 255), -1)
    cv2.putText(img, "LOGO", (630, 572), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    return img


def test_smart_mask_empty_on_uniform(plain_bgr):
    mask, report = build_mask_from_bgr(
        plain_bgr,
        DetectConfig(mode="smart", corners=("bottom-right",)),
    )
    assert int(np.count_nonzero(mask)) == 0
    assert report[0]["pixels"] == 0


def test_smart_mask_finds_corner_logo(corner_logo_bgr):
    mask, report = build_mask_from_bgr(
        corner_logo_bgr,
        DetectConfig(mode="smart", corners=("bottom-right",)),
    )
    assert report[0]["pixels"] > 0
    assert int(np.count_nonzero(mask)) > 0


def test_rect_mode_covers_corner_on_plain(plain_bgr):
    mask, report = build_mask_from_bgr(
        plain_bgr,
        DetectConfig(mode="rect", corners=("bottom-right",)),
    )
    assert report[0]["pixels"] > 0
    assert int(np.count_nonzero(mask)) > 0


def test_mask_to_regions_from_rect_mask(plain_bgr):
    mask, _ = build_mask_from_bgr(
        plain_bgr,
        DetectConfig(mode="rect", corners=("bottom-right",)),
    )
    regions = mask_to_regions(mask)
    assert len(regions) >= 1
    r = regions[0]
    assert r["width"] >= 8 and r["height"] >= 8


def test_detect_watermark_regions_file_smart_empty(tmp_path, plain_bgr):
    path = tmp_path / "plain.jpg"
    cv2.imwrite(str(path), plain_bgr)
    assert detect_watermark_regions(path, config=DetectConfig(mode="smart")) == []


def test_detect_watermark_regions_file_smart_hits(tmp_path, corner_logo_bgr):
    path = tmp_path / "wm.jpg"
    cv2.imwrite(str(path), corner_logo_bgr)
    regions = detect_watermark_regions(path, config=DetectConfig(mode="smart", corners=("bottom-right",)))
    assert len(regions) >= 1


def test_detect_watermark_regions_force_rect_on_plain(tmp_path, plain_bgr):
    path = tmp_path / "plain.jpg"
    cv2.imwrite(str(path), plain_bgr)
    regions = detect_watermark_regions(
        path,
        config=DetectConfig(mode="rect", corners=("bottom-right",)),
    )
    assert len(regions) == 1
