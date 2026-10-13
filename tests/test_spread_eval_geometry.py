from pathlib import Path

from PIL import Image, ImageDraw

from services.ingestion.spread_eval.geometry import extract_geometry


def _save(tmp_path: Path, image: Image.Image, name: str) -> Path:
    path = tmp_path / name
    image.save(path)
    return path


def test_central_black_rect_is_primary_and_high_contrast(tmp_path):
    img = Image.new("RGB", (400, 300), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle((140, 80, 260, 220), fill=(0, 0, 0))
    geom = extract_geometry(_save(tmp_path, img, "center.jpg"))
    assert geom.primary_box is not None
    assert 0.25 < geom.primary_box.cx < 0.75
    assert 0.25 < geom.primary_box.cy < 0.75
    assert geom.dual_peak is False
    assert geom.contrast_score >= 70


def test_two_side_blocks_mark_dual_peak(tmp_path):
    img = Image.new("RGB", (400, 300), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle((10, 40, 130, 260), fill=(0, 0, 0))
    draw.rectangle((270, 40, 390, 260), fill=(0, 0, 0))
    geom = extract_geometry(_save(tmp_path, img, "dual.jpg"))
    assert geom.dual_peak is True
    assert len(geom.competing_boxes) >= 1


def test_low_contrast_block_scores_low(tmp_path):
    img = Image.new("RGB", (400, 300), color=(180, 180, 180))
    draw = ImageDraw.Draw(img)
    draw.rectangle((120, 80, 280, 220), fill=(190, 190, 190))
    geom = extract_geometry(_save(tmp_path, img, "flat.jpg"))
    assert geom.contrast_score < 40
