from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.ingestion.image_intake_backfill import backfill_unscored_images
from src.db.engine import Base
from src.db.models.ingestion import ArticleImage, IngestedArticle, IngestionSource

_INTAKE = {"intake": {"min_file_bytes": 100, "bad_url_hints": ["logo"]}}


def _session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'backfill.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop"))
    session.add(
        IngestedArticle(id="art", source_id="src", canonical_url="https://example.com/a", title="a")
    )
    session.commit()
    return session


def _jpeg(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), color=(12, 34, 56)).save(path, quality=90)


def test_backfill_persists_passed_and_skips_scored_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    photo = tmp_path / "data" / "ingested" / "photo.jpg"
    _jpeg(photo)
    session.add(
        ArticleImage(
            id="photo",
            article_id="art",
            original_url="https://cdn.example/photo.jpg",
            local_path=path_relative_to_data(photo),
            download_status="ok",
            screen_status=None,
        )
    )
    session.commit()

    assert backfill_unscored_images(session, limit=10, config=_INTAKE) == 1
    session.commit()
    row = session.get(ArticleImage, "photo")
    assert row.screen_status == "passed"
    assert photo.is_file()

    assert backfill_unscored_images(session, limit=10, config=_INTAKE) == 0


def test_backfill_respects_limit_and_records_reject(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    for name in ("a", "b", "logo"):
        path = tmp_path / "data" / "ingested" / f"{name}.jpg"
        _jpeg(path)
        session.add(
            ArticleImage(
                id=name,
                article_id="art",
                original_url=f"https://cdn.example/{name}.jpg",
                local_path=path_relative_to_data(path),
                download_status="ok",
                screen_status=None,
            )
        )
    session.commit()

    assert backfill_unscored_images(session, limit=2, config=_INTAKE) == 2
    session.commit()
    remaining = (
        session.query(ArticleImage)
        .filter(ArticleImage.screen_status.is_(None))
        .count()
    )
    assert remaining == 1

    assert backfill_unscored_images(session, limit=10, config=_INTAKE) == 1
    session.commit()
    logo = session.get(ArticleImage, "logo")
    assert logo.screen_status == "rejected"
    assert logo.local_path is not None
    assert (tmp_path / "data" / "ingested" / "logo.jpg").is_file()
    assert backfill_unscored_images(session, limit=10, config=_INTAKE) == 0
