from pathlib import Path

from services.ingestion.image_content_dedupe import (
    ImageCandidate,
    choose_content_match,
    promote_file_to_content_store,
)
from services.ingestion.image_fingerprint import file_sha256


def _candidate(
    image_id: str,
    sha: str,
    dhash: str,
    *,
    linked: str | None = None,
    path: str = "data/ingested/a.jpg",
) -> ImageCandidate:
    return ImageCandidate(
        image_id=image_id,
        article_id="art-" + image_id,
        original_url="https://cdn.example/a.jpg",
        local_path=path,
        content_sha256=sha,
        image_dhash=dhash,
        linked_image_id=linked,
    )


def test_sha_match_wins_over_closer_dhash_id():
    sha_hit = _candidate("zzzz", "abc", "ffffffffffffffff")
    dhash_hit = _candidate("aaaa", "other", "000000000000003f")
    chosen = choose_content_match(
        [dhash_hit, sha_hit],
        sha256="abc",
        dhash="0000000000000000",
        max_distance=6,
    )
    assert chosen is sha_hit


def test_dhash_distance_6_links_and_7_does_not():
    near = _candidate("near", "other", "000000000000003f")
    far = _candidate("far", "else", "000000000000007f")
    assert choose_content_match([near], sha256="new", dhash="0000000000000000", max_distance=6) is near
    assert choose_content_match([far], sha256="new", dhash="0000000000000000", max_distance=6) is None


def test_promote_reuses_store_only_when_hash_matches(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    source = tmp_path / "original.jpg"
    source.write_bytes(b"canonical-bytes")
    stored = promote_file_to_content_store(source)
    assert stored is not None and stored.startswith("data/image-store/")
    assert file_sha256(source) in stored
    sha = file_sha256(source)
    bad = get_data_dir() / "image-store" / sha[:2] / f"{sha}.jpg"
    bad.write_bytes(b"not-the-same")
    other = tmp_path / "again.jpg"
    other.write_bytes(b"canonical-bytes")
    assert promote_file_to_content_store(other) is None
    assert bad.read_bytes() == b"not-the-same"
