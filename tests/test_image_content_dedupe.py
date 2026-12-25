from pathlib import Path

from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.ingestion.image_content_dedupe import (
    ImageCandidate,
    batch_has_same_url,
    choose_content_match,
    promote_file_to_content_store,
    referenced_image_paths,
    settle_downloaded_image,
    unlink_unreferenced_files,
)
from services.ingestion.image_fingerprint import file_sha256, image_dhash
from services.ingestion.image_intake import load_image_intake_config
from src.db.engine import Base
from src.db.models.ingestion import ArticleImage, IngestedArticle, IngestionSource

_PASS_INTAKE = {"intake": {"min_file_bytes": 100, "bad_url_hints": ["logo"]}}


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


def _session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'dedupe.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(IngestionSource(id="src", slug="src", display_name="T", adapter_class="noop"))
    session.add(
        IngestedArticle(id="old", source_id="src", canonical_url="https://example.com/old", title="old")
    )
    session.add(
        IngestedArticle(id="new", source_id="src", canonical_url="https://example.com/new", title="new")
    )
    session.commit()
    return session


def _jpeg(path: Path, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 360), color=color).save(path, quality=90)


def test_exact_bytes_link_promotes_store_and_deletes_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "src" / "old" / "images" / "img_001.jpg"
    _jpeg(original, (10, 20, 30))
    sha = file_sha256(original)
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/one.jpg?wx_fmt=jpeg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=sha,
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fresh = tmp_path / "data" / "ingested" / "src" / "new" / "images" / "img_001.jpg"
    fresh.parent.mkdir(parents=True, exist_ok=True)
    fresh.write_bytes(original.read_bytes())
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://other.example/two.jpg?wx_fmt=png",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields is not None
    assert fields["screen_reason"] == "linked_duplicate"
    assert fields["linked_image_id"] == "canon"
    assert fields["local_path"].startswith("data/image-store/")
    assert not fresh.is_file()
    assert session.get(ArticleImage, "canon").local_path == fields["local_path"]
    assert original.is_file()


def _pattern(path: Path, vertical: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (640, 360))
    pixels = image.load()
    for y in range(360):
        for x in range(640):
            band = (x // 20) % 2 if vertical else (y // 20) % 2
            pixels[x, y] = (255, 255, 255) if band == 0 else (0, 0, 0)
    image.save(path, quality=90)


def test_same_normalized_url_with_different_bytes_keeps_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "keep.jpg"
    fresh = tmp_path / "data" / "ingested" / "fresh.jpg"
    _pattern(original, vertical=True)
    _pattern(fresh, vertical=False)
    session.add(
        ArticleImage(
            id="other",
            article_id="old",
            original_url="https://mmbiz.qpic.cn/a?wx_fmt=jpeg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://mmbiz.qpic.cn/a?wx_fmt=png",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields is not None
    assert fields["screen_reason"] is None
    assert fields["linked_image_id"] is None
    assert fresh.is_file()
    assert session.get(ArticleImage, "other").local_path == path_relative_to_data(original)


def test_deleted_uncommitted_row_is_not_a_canonical(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (9, 9, 9))
    fresh.write_bytes(original.read_bytes())
    session.add(
        ArticleImage(
            id="going",
            article_id="new",
            original_url="https://cdn.example/old.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.flush()
    session.query(ArticleImage).filter_by(id="going").delete()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/brand-new.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields is not None
    assert fields["linked_image_id"] is None
    assert fresh.is_file()


def test_null_screen_that_fails_current_intake_is_not_canonical(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "logo-bytes.jpg"
    fresh = tmp_path / "data" / "ingested" / "fresh.jpg"
    _jpeg(original, (12, 12, 12))
    fresh.write_bytes(original.read_bytes())
    session.add(
        ArticleImage(
            id="old-logo",
            article_id="old",
            original_url="https://cdn.example/logo-mark.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status=None,
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/photo.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields["linked_image_id"] is None
    assert fields["screen_status"] == "passed"
    assert fresh.is_file()
    assert session.get(ArticleImage, "old-logo").screen_status is None
    assert session.get(ArticleImage, "old-logo").local_path == path_relative_to_data(original)


def test_unscored_image_is_not_a_dedupe_source(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (3, 4, 5))
    fresh.write_bytes(original.read_bytes())
    session.add(
        ArticleImage(
            id="unscored",
            article_id="old",
            original_url="https://cdn.example/photo.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status=None,
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/another.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields["linked_image_id"] is None
    assert fields["screen_status"] == "passed"
    assert fresh.is_file()
    assert session.get(ArticleImage, "unscored").screen_status is None


def test_exact_match_looks_up_sha256_in_sql(tmp_path, monkeypatch):
    from sqlalchemy import event

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    other = tmp_path / "data" / "ingested" / "other.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (8, 8, 8))
    _jpeg(other, (9, 9, 1))
    fresh.write_bytes(original.read_bytes())
    sha = file_sha256(original)
    session.add_all(
        [
            ArticleImage(
                id="canon",
                article_id="old",
                original_url="https://cdn.example/one.jpg",
                local_path=path_relative_to_data(original),
                download_status="ok",
                screen_status="passed",
                content_sha256=sha,
                image_dhash=image_dhash(original),
            ),
            ArticleImage(
                id="noise",
                article_id="old",
                original_url="https://cdn.example/noise.jpg",
                local_path=path_relative_to_data(other),
                download_status="ok",
                screen_status="passed",
                content_sha256=file_sha256(other),
                image_dhash=image_dhash(other),
            ),
        ]
    )
    session.commit()
    selects: list[object] = []

    def grab(conn, cursor, statement, parameters, context, executemany):
        del conn, cursor, context, executemany
        if "article_images" in statement.lower() and statement.lstrip().lower().startswith("select"):
            selects.append(parameters)

    event.listen(session.get_bind(), "before_cursor_execute", grab)
    try:
        fields = settle_downloaded_image(
            session,
            article_id="new",
            original_url="https://cdn.example/two.jpg",
            local_path=path_relative_to_data(fresh),
            sha256=sha,
            download_status="ok",
            batch=[],
            config=_PASS_INTAKE,
        )
    finally:
        event.remove(session.get_bind(), "before_cursor_execute", grab)
    assert fields["linked_image_id"] == "canon"
    assert sha in " ".join(str(item) for item in selects)


def test_preloaded_near_index_links_without_another_dhash_query(tmp_path, monkeypatch):
    from sqlalchemy import event

    from services.ingestion.image_content_dedupe import load_near_dhash_index

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (1, 2, 3))
    _jpeg(fresh, (4, 5, 6))
    fresh_dhash = image_dhash(fresh)
    session.add(
        ArticleImage(
            id="near",
            article_id="old",
            original_url="https://cdn.example/near.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256="0" * 64,
            image_dhash=fresh_dhash,
        )
    )
    session.commit()
    near_index = load_near_dhash_index(session)
    selects: list[str] = []

    def grab(conn, cursor, statement, parameters, context, executemany):
        del conn, cursor, parameters, context, executemany
        if "article_images" in statement.lower() and statement.lstrip().lower().startswith("select"):
            selects.append(statement.lower())

    event.listen(session.get_bind(), "before_cursor_execute", grab)
    try:
        fields = settle_downloaded_image(
            session,
            article_id="new",
            original_url="https://cdn.example/fresh.jpg",
            local_path=path_relative_to_data(fresh),
            sha256=file_sha256(fresh),
            download_status="ok",
            batch=[],
            config=_PASS_INTAKE,
            near_index=near_index,
        )
    finally:
        event.remove(session.get_bind(), "before_cursor_execute", grab)

    assert fields["linked_image_id"] == "near"
    assert any("content_sha256" in statement for statement in selects)
    assert not any("image_dhash" in statement and "content_sha256" not in statement for statement in selects)


def test_near_dhash_links_without_exact_sha(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (1, 2, 3))
    _jpeg(fresh, (4, 5, 6))
    fresh_dhash = image_dhash(fresh)
    assert fresh_dhash is not None
    session.add(
        ArticleImage(
            id="near",
            article_id="old",
            original_url="https://cdn.example/near.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256="0" * 64,
            image_dhash=fresh_dhash,
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/fresh.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields["linked_image_id"] == "near"
    assert not fresh.is_file()


def test_dedupe_disabled_keeps_both_files_and_writes_own_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (4, 5, 6))
    fresh.write_bytes(original.read_bytes())
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/a.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/b.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config={"intake": {"dedupe_enabled": False, "min_file_bytes": 100}},
    )
    assert fields["linked_image_id"] is None
    assert fields["content_sha256"] == file_sha256(fresh)
    assert fresh.is_file()


def test_yaml_defaults_dedupe_on_with_distance_6():
    text = open("config/image_scoring.yaml", encoding="utf-8").read()
    assert "dedupe_enabled: true" in text
    assert "dhash_max_distance: 6" in text
    settings = load_image_intake_config({"intake": {}})
    assert settings["dedupe_enabled"] is True
    assert settings["dhash_max_distance"] == 6


def test_same_article_batch_match_drops_the_row(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    first = tmp_path / "data" / "ingested" / "first.jpg"
    second = tmp_path / "data" / "ingested" / "second.jpg"
    _jpeg(first, (7, 8, 9))
    second.write_bytes(first.read_bytes())
    sha = file_sha256(first)
    batch = [
        ImageCandidate(
            image_id=None,
            article_id="new",
            original_url="https://cdn.example/first.jpg",
            local_path=path_relative_to_data(first),
            content_sha256=sha,
            image_dhash=image_dhash(first),
            linked_image_id=None,
        )
    ]
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/second.jpg",
        local_path=path_relative_to_data(second),
        sha256=sha,
        download_status="ok",
        batch=batch,
        config=_PASS_INTAKE,
    )
    assert fields is None
    assert not second.is_file()
    assert first.is_file()
    assert not (tmp_path / "data" / "image-store").exists()


def test_store_copy_failure_keeps_the_new_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "old.jpg"
    fresh = tmp_path / "data" / "ingested" / "new.jpg"
    _jpeg(original, (15, 16, 17))
    fresh.write_bytes(original.read_bytes())
    stored = path_relative_to_data(original)
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/a.jpg",
            local_path=stored,
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    monkeypatch.setattr(
        "services.ingestion.image_content_dedupe.promote_file_to_content_store",
        lambda source: None,
    )
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/b.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
    )
    assert fields["linked_image_id"] is None
    assert fields["content_sha256"] == file_sha256(fresh)
    assert fresh.is_file()
    assert session.get(ArticleImage, "canon").local_path == stored


def test_hard_reject_does_not_delete_a_shared_file(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data
    from services.ingestion.image_intake import apply_intake_to_article_image_row

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    shared = tmp_path / "data" / "ingested" / "shared.jpg"
    _jpeg(shared, (30, 30, 30))
    stored = path_relative_to_data(shared)
    session.add(
        ArticleImage(
            id="owner",
            article_id="old",
            original_url="https://cdn.example/owner.jpg",
            local_path=stored,
            download_status="ok",
            screen_status="passed",
            width=640,
            height=360,
            byte_size=shared.stat().st_size,
        )
    )
    session.add(
        ArticleImage(
            id="reject-me",
            article_id="new",
            original_url="https://cdn.example/reject.jpg",
            local_path="/data/ingested/shared.jpg",
            download_status="ok",
            screen_status="passed",
            width=640,
            height=360,
            byte_size=shared.stat().st_size,
        )
    )
    session.commit()
    row = session.get(ArticleImage, "reject-me")
    apply_intake_to_article_image_row(
        row,
        config={"intake": {"min_short_edge": 10000, "min_file_bytes": 1, "bad_url_hints": []}},
    )
    session.commit()
    assert row.local_path is None
    assert row.screen_status == "rejected"
    assert shared.is_file()


def test_unlink_skips_referenced_file_and_keeps_content_store(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    images = tmp_path / "data" / "ingested" / "src" / "new" / "images"
    shared = images / "img_001.jpg"
    loose = images / "img_002.jpg"
    _jpeg(shared, (1, 1, 1))
    _jpeg(loose, (2, 2, 2))
    store = tmp_path / "data" / "image-store" / "ab" / "abcd.jpg"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_bytes(b"store")
    session.add(
        ArticleImage(
            id="keep",
            article_id="old",
            original_url="https://cdn.example/shared.jpg",
            local_path=path_relative_to_data(shared),
            download_status="ok",
            screen_status="passed",
            content_sha256="abc",
        )
    )
    session.commit()
    referenced = referenced_image_paths(session, exclude_article_id="new")
    unlink_unreferenced_files(images, referenced)
    assert shared.is_file()
    assert not loose.is_file()
    assert store.is_file()


def test_batch_url_skip_ignores_other_article_query_string():
    batch = [
        ImageCandidate(
            image_id=None,
            article_id="new",
            original_url="https://cdn.example/a.jpg?x=1",
            local_path="data/ingested/a.jpg",
            content_sha256="abc",
            image_dhash=None,
            linked_image_id=None,
        )
    ]
    assert batch_has_same_url("https://cdn.example/a.jpg?x=2", batch) is True
    assert batch_has_same_url("https://cdn.example/b.jpg", batch) is False


def test_embedded_frame_uses_settle_and_links(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data
    from services.ingestion.article_video_intake import intake_embedded_videos

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "still.jpg"
    original.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (640, 360))
    pixels = image.load()
    for y in range(360):
        for x in range(640):
            pixels[x, y] = ((x * 3) % 256, (y * 5) % 256, (x + y) % 256)
    image.save(original, quality=95)
    session.add(
        ArticleImage(
            id="still",
            article_id="old",
            original_url="https://cdn.example/still.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    video = tmp_path / "data" / "videos" / "v.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"placeholder")
    frame = tmp_path / "data" / "ingested" / "src" / "new" / "images" / "v1_frame_01.jpg"
    frame.parent.mkdir(parents=True, exist_ok=True)
    frame.write_bytes(original.read_bytes())
    monkeypatch.setattr(
        "services.ingestion.article_video_intake.download_article_video",
        lambda *args, **kwargs: {"success": True, "local_path": "data/videos/v.mp4"},
    )
    monkeypatch.setattr(
        "services.ingestion.article_video_intake.extract_video_frame_paths",
        lambda *args, **kwargs: [frame],
    )
    records = intake_embedded_videos(
        ["https://cdn.example/clip.mp4"],
        images_dir=frame.parent,
        referer="https://cdn.example/page",
        start_sort_order=0,
        session=session,
        article_id="new",
        batch=[],
    )
    assert len(records) == 1
    assert records[0]["screen_reason"] == "linked_duplicate"
    assert records[0]["linked_image_id"] == "still"
    assert not frame.is_file()


def _record_sql(session):
    from sqlalchemy import event

    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(session.get_bind(), "before_cursor_execute", record)
    return statements


def test_exact_only_duplicate_is_sha_lookup_and_skips_qr(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()

    def reject_qr(_path):
        raise AssertionError("exact duplicate should not run QR detection")

    monkeypatch.setattr(
        "services.ingestion.image_qrcode_detect.image_contains_qrcode",
        reject_qr,
    )
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "src" / "old" / "images" / "img_001.jpg"
    _jpeg(original, (10, 20, 30))
    sha = file_sha256(original)
    session.add(
        ArticleImage(
            id="canon",
            article_id="old",
            original_url="https://cdn.example/one.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=sha,
            image_dhash="ffff",
        )
    )
    session.commit()
    fresh = tmp_path / "data" / "ingested" / "src" / "new" / "images" / "img_001.jpg"
    fresh.parent.mkdir(parents=True, exist_ok=True)
    fresh.write_bytes(original.read_bytes())
    statements = _record_sql(session)
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://other.example/two.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=sha,
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
        exact_only=True,
    )
    assert fields is not None
    assert fields["linked_image_id"] == "canon"
    assert fields["screen_reason"] == "linked_duplicate"
    assert not fresh.is_file()
    selects = [item.lower() for item in statements if item.lower().lstrip().startswith("select")]
    assert any("content_sha256" in item for item in selects)
    assert not any("image_dhash" in item and "content_sha256" not in item for item in selects)


def test_exact_only_keeps_different_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "keep.jpg"
    fresh = tmp_path / "data" / "ingested" / "fresh.jpg"
    _jpeg(original, (1, 2, 3))
    _jpeg(fresh, (4, 5, 6))
    session.add(
        ArticleImage(
            id="other",
            article_id="old",
            original_url="https://cdn.example/keep.jpg",
            local_path=path_relative_to_data(original),
            download_status="ok",
            screen_status="passed",
            content_sha256=file_sha256(original),
            image_dhash=image_dhash(original),
        )
    )
    session.commit()
    fields = settle_downloaded_image(
        session,
        article_id="new",
        original_url="https://cdn.example/fresh.jpg",
        local_path=path_relative_to_data(fresh),
        sha256=file_sha256(fresh),
        download_status="ok",
        batch=[],
        config=_PASS_INTAKE,
        exact_only=True,
    )
    assert fields is not None
    assert fields.get("linked_image_id") is None
    assert fresh.is_file()


def test_retarget_updates_same_sha_without_full_path_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir, path_relative_to_data

    from services.ingestion.image_content_dedupe import retarget_rows_to_store

    get_data_dir.cache_clear()
    session = _session(tmp_path)
    original = tmp_path / "data" / "ingested" / "src" / "old" / "images" / "img_001.jpg"
    _jpeg(original, (10, 20, 30))
    sha = file_sha256(original)
    session.add_all(
        [
            ArticleImage(
                id="canon",
                article_id="old",
                original_url="https://cdn.example/one.jpg",
                local_path=path_relative_to_data(original),
                download_status="ok",
                screen_status="passed",
                content_sha256=sha,
            ),
            ArticleImage(
                id="noise",
                article_id="other",
                original_url="https://cdn.example/noise.jpg",
                local_path="data/ingested/missing/noise.jpg",
                download_status="ok",
                screen_status="passed",
                content_sha256="0" * 64,
            ),
        ]
    )
    session.commit()
    store = "data/image-store/ab/abcd.jpg"
    statements = _record_sql(session)
    retarget_rows_to_store(session, path_relative_to_data(original), store, sha, "abcd")
    selects = [
        item.lower()
        for item in statements
        if "from article_images" in item.lower() and "article_images.id =" not in item.lower()
    ]
    assert selects
    for item in selects:
        where = item.split("where", 1)[-1]
        assert "content_sha256" in where
    session.flush()
    assert session.get(ArticleImage, "canon").local_path == store
    assert session.get(ArticleImage, "noise").local_path == "data/ingested/missing/noise.jpg"
