"""Auto-clean with default OpenCV smart detector (TDD)."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from services.ingestion.watermark_clean import clean_images_for_render
from src.utils.paths import to_data_url_path


class _Inpaint:
    def is_available(self):
        return True

    def inpaint(self, image_path, regions, output_path):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        Image.open(image_path).save(output_path)
        return output_path


def _corner_logo(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = np.full((600, 800, 3), 120, dtype=np.uint8)
    cv2.rectangle(img, (620, 540), (790, 585), (255, 255, 255), -1)
    cv2.putText(img, "LOGO", (630, 572), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    cv2.imwrite(str(path), img)
    return path


def test_opencv_smart_cleans_corner_logo(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "services.watermark_detect.config.load_watermark_detect_config",
        lambda: {
            "backend": "opencv_smart",
            "mode": "smart",
            "corners": "all",
            "width_ratio": 0.32,
            "height_ratio": 0.20,
            "padding_px": 6,
        },
    )
    src = _corner_logo(tmp_path / "shot.jpg")
    result = clean_images_for_render([str(src)], inpaint=_Inpaint())
    key = to_data_url_path(src)
    assert result[key].status == "cleaned"
    assert result[key].cleaned_path


def test_opencv_smart_skips_plain(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "services.watermark_detect.config.load_watermark_detect_config",
        lambda: {"backend": "opencv_smart", "mode": "smart", "corners": "all"},
    )
    src = tmp_path / "plain.jpg"
    Image.new("RGB", (400, 300), (180, 180, 180)).save(src)
    result = clean_images_for_render([str(src)], inpaint=_Inpaint())
    key = to_data_url_path(src)
    assert result[key].status == "skipped"
    assert result[key].reason == "no_regions"


def test_vl_backend_still_needs_vision(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "services.watermark_detect.config.load_watermark_detect_config",
        lambda: {"backend": "vl"},
    )
    monkeypatch.setattr(
        "services.model_config.registry.get_vision_client",
        lambda: (None, None),
    )
    src = tmp_path / "a.jpg"
    Image.new("RGB", (40, 40), (1, 2, 3)).save(src)
    result = clean_images_for_render([str(src)])
    assert result[to_data_url_path(src)].reason == "vision_unavailable"
