from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.ingestion.image_content_dedupe import backfill_image_hashes
from services.ingestion.image_fingerprint import file_sha256, image_dhash
from src.db.engine import Base
from src.db.models.ingestion import ArticleImage, IngestedArticle, IngestionSource


def _session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'hash.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop"))
    session.flush()
    session.add(
        IngestedArticle(id="old", source_id="src", canonical_url="https://example.com/old", title="old")
    )
    session.commit()
    return session


def _jpeg(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), color=color).save(path, quality=90)


def test_backfill_writes_sha_for_readable_file_and_skips_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    good = tmp_path / "data" / "ingested" / "good.jpg"
    _jpeg(good, (3, 4, 5))
    missing = tmp_path / "data" / "ingested" / "gone.jpg"
    session.add(
        ArticleImage(
            id="good",
            article_id="old",
            original_url="https://cdn.example/good.jpg",
            local_path=path_relative_to_data(good),
            download_status="ok",
            screen_status=None,
        )
    )
    session.add(
        ArticleImage(
            id="gone",
            article_id="old",
            original_url="https://cdn.example/gone.jpg",
            local_path=path_relative_to_data(missing),
            download_status="ok",
            screen_status="passed",
        )
    )
    session.add(
        ArticleImage(
            id="rejected",
            article_id="old",
            original_url="https://cdn.example/no.jpg",
            local_path=path_relative_to_data(good),
            download_status="ok",
            screen_status="rejected",
        )
    )
    session.commit()
    stats = backfill_image_hashes(session)
    assert stats["updated"] == 1
    assert stats["skipped_missing"] == 1
    row = session.get(ArticleImage, "good")
    assert row.content_sha256 == file_sha256(good)
    assert row.image_dhash == image_dhash(good)
    assert row.screen_status is None
    assert row.linked_image_id is None
    assert session.get(ArticleImage, "rejected").content_sha256 is None
    again = backfill_image_hashes(session)
    assert again["updated"] == 0


def test_backfill_writes_sha_when_dhash_cannot_be_computed(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    blob = tmp_path / "data" / "ingested" / "note.bin"
    blob.parent.mkdir(parents=True, exist_ok=True)
    blob.write_bytes(b"not-an-image")
    stored = path_relative_to_data(blob)
    session.add(
        ArticleImage(
            id="blob",
            article_id="old",
            original_url="https://cdn.example/note.bin",
            local_path=stored,
            download_status="ok",
            screen_status="passed",
        )
    )
    session.commit()
    stats = backfill_image_hashes(session)
    row = session.get(ArticleImage, "blob")
    assert stats["sha_only"] == 1
    assert row.content_sha256 == file_sha256(blob)
    assert row.image_dhash is None
    assert row.local_path == stored
    assert row.linked_image_id is None
