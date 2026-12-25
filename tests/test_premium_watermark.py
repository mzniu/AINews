"""Watermark detection when images are selected, and removal for one image."""
from __future__ import annotations

from PIL import Image

from services.premium_video.watermark import inspect_path, remove_watermark


class _Image:
    def __init__(self, path: str):
        self.local_path = path


class _Session:
    def __init__(self, image):
        self.image = image

    def get(self, _model, key):
        if key == "img1":
            return self.image
        return None


def test_missing_file_stays_unchecked(tmp_path):
    assert inspect_path(str(tmp_path / "gone.png")) == {
        "watermark": None,
        "watermark_checked": False,
    }


def test_selection_records_a_detected_watermark(monkeypatch, tmp_path):
    src = tmp_path / "shot.png"
    Image.new("RGB", (40, 40), "white").save(src)
    monkeypatch.setattr(
        "services.image_watermark_detect.detect_watermark_regions",
        lambda _path: [{"x": 1, "y": 1, "width": 10, "height": 10}],
    )
    assert inspect_path(str(src))["watermark"] is True


def test_remove_keeps_the_cleaned_file_for_render(monkeypatch, tmp_path):
    src = tmp_path / "shot.png"
    cleaned = tmp_path / "shot_agent_clean.png"
    Image.new("RGB", (40, 40), "white").save(src)
    Image.new("RGB", (40, 40), "black").save(cleaned)
    monkeypatch.setattr(
        "services.image_watermark_detect.detect_watermark_regions",
        lambda _path: [{"x": 1, "y": 1, "width": 10, "height": 10}],
    )
    monkeypatch.setattr(
        "services.watermark_inpaint.inpaint_regions",
        lambda *_args, **_kwargs: cleaned,
    )
    pack = {"images": [{"id": "img1", "description": "展位空桌"}]}
    note = remove_watermark(_Session(_Image(str(src))), pack, "img1")
    row = pack["images"][0]
    assert "已去掉水印" in note
    assert row["watermark"] is False
    assert row["clean"]["status"] == "cleaned"
    assert row["clean"]["cleaned_path"] == str(cleaned)


def test_remove_reports_a_clear_image(monkeypatch, tmp_path):
    src = tmp_path / "plain.png"
    Image.new("RGB", (40, 40), "white").save(src)
    monkeypatch.setattr(
        "services.image_watermark_detect.detect_watermark_regions",
        lambda _path: [],
    )
    pack = {"images": [{"id": "img1"}]}
    note = remove_watermark(_Session(_Image(str(src))), pack, "img1")
    assert note == "这张图没有检出水印，不用去"
    assert pack["images"][0]["watermark"] is False
