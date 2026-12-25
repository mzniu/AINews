"""第一财经 adapter（API + HTML fixtures）。"""
from pathlib import Path

from services.ingestion.adapters.base import ArticleRef
from services.ingestion.adapters.yicai_news import YicaiNewsAdapter

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "yicai"


def test_parse_list_from_fixture():
    import json

    payload = json.loads((FIXTURE_DIR / "getlatest.json").read_text(encoding="utf-8"))
    adapter = YicaiNewsAdapter(
        source_id="yicai_articles",
        base_url="https://www.yicai.com",
    )
    items = adapter.parse_list_payload(payload)
    assert len(items) >= 10
    assert all("/news/" in i.url for i in items)
    assert "/brief/" not in items[0].url
    assert items[0].title
    assert items[0].extra.get("yicai_news_id")


def test_parse_brief_list_from_fixture():
    import json

    payload = json.loads((FIXTURE_DIR / "getbrieflist.json").read_text(encoding="utf-8"))
    adapter = YicaiNewsAdapter(
        source_id="yicai_brief",
        base_url="https://www.yicai.com",
        list_mode="brief",
    )
    items = adapter.parse_list_payload(payload)
    assert len(items) >= 8
    assert all("/brief/" in i.url for i in items)
    assert items[0].summary
    assert items[0].extra.get("yicai_brief")


def test_brief_detail_from_ref():
    adapter = YicaiNewsAdapter(
        source_id="yicai_brief",
        base_url="https://www.yicai.com",
        list_mode="brief",
    )
    ref = ArticleRef(
        url="https://www.yicai.com/brief/103438746.html",
        title="罗马尼亚央行维持基准利率不变",
        summary="罗马尼亚央行将基准利率维持在6.50%不变。",
        extra={"yicai_brief": True, "live_content": "罗马尼亚央行将基准利率维持在6.50%不变。"},
    )
    detail = adapter.fetch_detail(ref)
    assert "罗马尼亚" in detail.content_text
    assert detail.theme == "宏观财经"


def test_parse_detail_from_fixture():
    html = (FIXTURE_DIR / "detail_sample.html").read_text(encoding="utf-8")
    adapter = YicaiNewsAdapter(
        source_id="yicai_articles",
        base_url="https://www.yicai.com",
    )
    detail = adapter.parse_detail_html(
        html,
        url="https://www.yicai.com/news/103438676.html",
    )
    assert "刑诉法" in detail.title or len(detail.title) >= 8
    assert len(detail.content_text) > 500
    assert detail.published_at is not None or detail.summary
    assert detail.theme == "宏观财经"
