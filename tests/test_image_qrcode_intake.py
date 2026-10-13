"""QR code detection at post-download intake."""
from __future__ import annotations

from pathlib import Path

import cv2
import pytest
from PIL import Image

from services.ingestion.image_intake import process_post_download_intake, screen_image_intake
from services.ingestion.image_qrcode_detect import image_contains_qrcode

_TEST_CFG = {
    "intake": {
        "min_file_bytes": 1000,
        "min_short_edge": 200,
        "qrcode_detect": True,
    },
}


def _write_qrcode_image(path: Path, payload: str = "https://example.com/promo") -> None:
    encoder = cv2.QRCodeEncoder_create()
    matrix = encoder.encode(payload)
    scaled = cv2.resize(matrix, (400, 400), interpolation=cv2.INTER_NEAREST)
    canvas = cv2.cvtColor(scaled, cv2.COLOR_GRAY2BGR)
    cv2.imwrite(str(path), canvas)


def test_image_contains_qrcode_on_encoded_image(tmp_path):
    path = tmp_path / "qr.png"
    _write_qrcode_image(path)
    assert image_contains_qrcode(path) is True


def test_image_contains_qrcode_false_on_plain(tmp_path):
    path = tmp_path / "plain.jpg"
    Image.new("RGB", (640, 480), color=(120, 130, 140)).save(path)
    assert image_contains_qrcode(path) is False


def test_intake_marks_qrcode_unavailable_keeps_file(tmp_path):
    path = tmp_path / "with_qr.jpg"
    _write_qrcode_image(path)
    result = screen_image_intake(
        original_url="https://cdn.example.com/photo.jpg",
        local_path=str(path),
        width=400,
        height=400,
        byte_size=path.stat().st_size,
        download_status="ok",
        config=_TEST_CFG,
    )
    assert not result.passed
    assert not result.hard_reject
    assert result.reason == "qrcode"

    fields = process_post_download_intake(
        original_url="https://cdn.example.com/photo.jpg",
        download_status="ok",
        local_path=str(path),
        config=_TEST_CFG,
    )
    assert fields.get("screen_status") == "unavailable"
    assert fields.get("download_status") == "rejected"
    assert fields.get("screen_reason") == "qrcode"
    assert fields.get("local_path") == str(path)
    assert path.is_file()


def test_intake_qrcode_disabled(tmp_path):
    path = tmp_path / "with_qr.jpg"
    _write_qrcode_image(path)
    cfg = {"intake": {"qrcode_detect": False, "min_short_edge": 200}}
    result = screen_image_intake(
        original_url="https://cdn.example.com/photo.jpg",
        local_path=str(path),
        width=400,
        height=400,
        byte_size=path.stat().st_size,
        download_status="ok",
        config=cfg,
    )
    assert result.passed
