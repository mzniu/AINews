import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.materials import build_story_pack, open_article
from src.db.engine import Base
from src.db.models.ingestion import (
    ArticleImage,
    IngestedArticle,
    IngestionSource,
    Story,
    StoryArticle,
)
import src.db.models.premium_video  # noqa: F401


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()


def _source(session) -> IngestionSource:
    source = IngestionSource(
        id="src",
        slug="src",
        display_name="src",
        adapter_class="test",
    )
    session.add(source)
    session.flush()
    return source


def _article(session, source, *, url, title, text, story_id=None) -> IngestedArticle:
    article = IngestedArticle(
        source_id=source.id,
        canonical_url=url,
        title=title,
        content_text=text,
        story_id=story_id,
    )
    session.add(article)
    session.flush()
    return article


def test_pack_keeps_entry_and_primary_and_dedupes_images(session):
    source = _source(session)
    story = Story(canonical_title="同题", primary_article_id=None)
    session.add(story)
    session.flush()
    entry = _article(session, source, url="https://e", title="入口", text="入" * 100, story_id=story.id)
    primary = _article(session, source, url="https://p", title="主稿", text="主" * 100, story_id=story.id)
    extra = _article(session, source, url="https://x", title="第三", text="三" * 50000, story_id=story.id)
    story.primary_article_id = primary.id
    for article, score in ((entry, 1.0), (primary, 0.9), (extra, 0.8)):
        session.add(StoryArticle(story_id=story.id, article_id=article.id, similarity_score=score))
    first = ArticleImage(
        article_id=entry.id,
        original_url="https://img.example/a.png",
        local_path="a.png",
        download_status="ok",
        content_sha256="same",
        sort_order=0,
    )
    second = ArticleImage(
        article_id=primary.id,
        original_url="https://img.example/b.png",
        local_path="b.png",
        download_status="ok",
        content_sha256="same",
        sort_order=1,
    )
    session.add_all([first, second])
    session.flush()

    pack = build_story_pack(session, entry.id, renderable=lambda _path: True)
    loaded = {row["id"] for row in pack["articles"] if row["loaded"]}
    assert entry.id in loaded and primary.id in loaded
    assert len(pack["images"]) == 1
    assert pack["images"][0]["id"] == first.id
    assert pack["images"][0]["source_title"] == "入口"
    assert pack["images"][0]["source_url"] == "https://e"
    assert pack["articles"][0]["source_url"] == "https://e"
    extra_row = next(row for row in pack["articles"] if row["id"] == extra.id)
    assert extra_row["loaded"] is True
    assert extra_row["truncated"] is True
    assert len(extra_row["text"]) == 8000


def test_article_without_story_is_alone(session):
    source = _source(session)
    entry = _article(session, source, url="https://solo", title="单篇", text="只有这篇")
    pack = build_story_pack(session, entry.id)
    assert pack["story_id"] is None
    assert [row["id"] for row in pack["articles"]] == [entry.id]
    assert pack["has_body"] is True


def test_empty_bodies_are_flagged(session):
    source = _source(session)
    entry = IngestedArticle(source_id=source.id, canonical_url="https://empty", title="空", content_text="", summary="")
    session.add(entry)
    session.flush()
    pack = build_story_pack(session, entry.id)
    assert pack["has_body"] is False


def test_open_unloads_lowest_similarity_optional(session):
    source = _source(session)
    story = Story(canonical_title="满", primary_article_id=None)
    session.add(story)
    session.flush()
    entry = _article(session, source, url="https://e2", title="入口", text="入" * 8000, story_id=story.id)
    primary = _article(session, source, url="https://p2", title="主稿", text="主" * 8000, story_id=story.id)
    story.primary_article_id = primary.id
    optionals = []
    for index in range(4):
        article = _article(
            session,
            source,
            url=f"https://o{index}",
            title=f"可选{index}",
            text="选" * 8000,
            story_id=story.id,
        )
        optionals.append(article)
    session.add(StoryArticle(story_id=story.id, article_id=entry.id, similarity_score=1))
    session.add(StoryArticle(story_id=story.id, article_id=primary.id, similarity_score=1))
    for index, article in enumerate(optionals):
        session.add(StoryArticle(
            story_id=story.id,
            article_id=article.id,
            similarity_score=0.1 * (index + 1),
        ))
    session.flush()
    pack = build_story_pack(session, entry.id)
    loaded = {row["id"] for row in pack["articles"] if row["loaded"]}
    assert optionals[0].id not in loaded
    opened = open_article(pack, optionals[0].id)
    loaded_after = {row["id"] for row in opened["articles"] if row["loaded"]}
    assert optionals[0].id in loaded_after
    assert entry.id in loaded_after and primary.id in loaded_after
    assert opened["char_count"] <= 40000
