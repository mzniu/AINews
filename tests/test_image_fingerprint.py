import hashlib
from pathlib import Path

from PIL import Image

from services.ingestion.image_fingerprint import file_sha256, hamming_distance, image_dhash


def test_file_sha256_is_lowercase_hex_of_file_bytes(tmp_path: Path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"same-bytes")
    assert file_sha256(path) == hashlib.sha256(b"same-bytes").hexdigest()
    assert file_sha256(tmp_path / "missing.bin") is None


def test_hamming_distance_counts_bits():
    assert hamming_distance("0000000000000000", "000000000000003f") == 6
    assert hamming_distance("0000000000000000", "000000000000007f") == 7


def test_image_dhash_is_stable_for_the_same_pixels(tmp_path: Path):
    path = tmp_path / "solid.jpg"
    Image.new("RGB", (640, 360), color=(20, 40, 60)).save(path, quality=90)
    again = tmp_path / "solid-again.jpg"
    Image.new("RGB", (640, 360), color=(20, 40, 60)).save(again, quality=40)
    first = image_dhash(path)
    second = image_dhash(again)
    assert first is not None and len(first) == 16
    assert hamming_distance(first, second) <= 6
    assert image_dhash(tmp_path / "missing.jpg") is None
