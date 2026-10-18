from pathlib import Path
from unittest.mock import patch

from PIL import Image

from services.ingestion.asset_downloader import download_image


def test_download_does_not_overwrite_a_reserved_path(tmp_path: Path):
    kept = tmp_path / "img_001.jpg"
    Image.new("RGB", (640, 360), color="blue").save(kept, quality=90)
    original = kept.read_bytes()
    with patch(
        "services.ingestion.asset_downloader._fetch_image_bytes",
        return_value=(original, "image/jpeg", ""),
    ):
        result = download_image(
            "https://cdn.example/new.jpg",
            tmp_path,
            index=1,
            reserved_paths={kept.resolve()},
        )
    assert result["success"] is True
    assert result["sha256"]
    assert not result["local_path"].endswith("img_001.jpg")
    assert kept.read_bytes() == original


def test_orchestrator_persists_hash_columns():
    text = Path("services/ingestion/orchestrator.py").read_text(encoding="utf-8")
    assert text.count('content_sha256=image.get("content_sha256")') == 2
    assert text.count('image_dhash=image.get("image_dhash")') == 2
    assert text.count('linked_image_id=image.get("linked_image_id")') == 2
