from datetime import datetime

from src.db.models.ingestion import IngestedArticle, IngestionSource
from tests.media_agent_fakes import make_article, memory_session


def test_paste_opens_existing_article_and_disabled_source_is_not_scheduled():
    from services.media_agent.paste import PASTE_SOURCE_ID, paste_url
    from services.media_agent.works import create_work, open_for_article

    session = memory_session()
    article = make_article(session, canonical_url="https://example.com/news")
    existing, _created = open_for_article(session, article.id)
    blank = create_work(session)
    found = paste_url(
        session,
        "https://example.com/news?utm_source=1",
        work=blank,
        fetch=lambda url: (_ for _ in ()).throw(AssertionError("fetched")),
    )
    assert found["work_id"] == existing.id
    assert found["created_article"] is False

    def fetch(_url):
        return {"title": "新稿", "content_text": "正文", "images": []}

    created = paste_url(session, "https://example.com/new", work=None, fetch=fetch)
    source = session.get(IngestionSource, PASTE_SOURCE_ID)
    assert source.enabled is False
    assert created["created_article"] is True
    assert source.schedule_cron == ""


def test_paste_fetch_error_does_not_create_work():
    from services.media_agent.paste import paste_url
    from services.media_agent.works import list_works

    session = memory_session()

    def fetch(_url):
        raise RuntimeError("抓取失败")

    result = paste_url(session, "https://example.com/missing", work=None, fetch=fetch)
    assert "抓取失败" in result["error"]
    assert list_works(session) == []


def test_paste_uses_newest_duplicate():
    from services.media_agent.paste import paste_url

    session = memory_session()
    older = make_article(session, canonical_url="https://example.com/dup", title="旧")
    session.add(
        IngestionSource(
            id="other",
            slug="other",
            display_name="other",
            adapter_class="manual",
            enabled=False,
        )
    )
    newer = IngestedArticle(
        source_id="other",
        canonical_url="https://example.com/dup",
        title="新",
        content_text="正文",
        created_at=datetime(2024, 1, 1),
    )
    older.created_at = datetime(2020, 1, 1)
    session.add(newer)
    session.flush()
    found = paste_url(session, "https://example.com/dup", work=None, fetch=lambda url: (_ for _ in ()).throw(AssertionError("fetched")))
    assert found["article_id"] == newer.id
