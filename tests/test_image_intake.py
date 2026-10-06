"""Image intake screening rules."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from services.ingestion.image_intake import process_post_download_intake, screen_image_intake

_TEST_CFG = {"intake": {"min_file_bytes": 1000, "bad_url_hints": ["logo"]}}


def test_short_edge_360_hard_reject(tmp_path):
    path = tmp_path / "small.jpg"
    Image.new("RGB", (400, 300), color="red").save(path)
    result = screen_image_intake(
        original_url="https://cdn.example/a.jpg",
        local_path=str(path),
        width=400,
        height=300,
        byte_size=path.stat().st_size,
        download_status="ok",
        config=_TEST_CFG,
    )
    assert not result.passed
    assert result.hard_reject
    assert result.reason == "short_edge_below_min"


def test_pass_when_short_edge_meets_360(tmp_path):
    path = tmp_path / "ok.jpg"
    Image.new("RGB", (640, 360), color="blue").save(path)
    result = screen_image_intake(
        original_url="https://cdn.example/b.jpg",
        local_path=str(path),
        width=640,
        height=360,
        byte_size=path.stat().st_size,
        download_status="ok",
        config=_TEST_CFG,
    )
    assert result.passed


def test_bad_url_hint_hard_reject(tmp_path):
    path = tmp_path / "x.jpg"
    Image.new("RGB", (800, 600), color="green").save(path)
    result = screen_image_intake(
        original_url="https://cdn.example/logo-header.png",
        local_path=str(path),
        width=800,
        height=600,
        byte_size=path.stat().st_size,
        download_status="ok",
        config=_TEST_CFG,
    )
    assert not result.passed
    assert result.reason == "bad_url_hint"


def test_process_post_download_intake_deletes_hard_reject(tmp_path):
    path = tmp_path / "tiny.jpg"
    Image.new("RGB", (400, 300), color="red").save(path)
    rel = str(path)
    fields = process_post_download_intake(
        original_url="https://cdn.example/a.jpg",
        download_status="ok",
        local_path=rel,
        config=_TEST_CFG,
    )
    assert fields.get("screen_status") == "rejected"
    assert fields.get("download_status") == "rejected"
    assert fields.get("local_path") is None
    assert not path.is_file()
