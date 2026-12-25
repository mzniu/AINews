"""华尔街见闻 adapter（API fixtures）。"""
from pathlib import Path

from services.ingestion.adapters.base import ArticleRef
from services.ingestion.adapters.wallstreetcn_news import WallstreetcnNewsAdapter

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "wallstreetcn"


def test_parse_list_from_fixture():
    import json

    payload = json.loads((FIXTURE_DIR / "information_flow.json").read_text(encoding="utf-8"))
    adapter = WallstreetcnNewsAdapter(
        source_id="wallstreetcn_articles",
        base_url="https://wallstreetcn.com",
    )
    items = adapter.parse_list_payload(payload)
    assert len(items) >= 8
    assert all("/articles/" in i.url for i in items)
    assert all("/member/" not in i.url for i in items)
    assert items[0].title
    assert items[0].extra.get("wallstreetcn_id")


def test_parse_detail_from_fixture():
    import json

    payload = json.loads((FIXTURE_DIR / "article_detail_sample.json").read_text(encoding="utf-8"))
    adapter = WallstreetcnNewsAdapter(
        source_id="wallstreetcn_articles",
        base_url="https://wallstreetcn.com",
    )
    ref = ArticleRef(
        url="https://wallstreetcn.com/articles/3785823",
        title="placeholder",
        extra={"wallstreetcn_id": 3785823},
    )
    detail = adapter.parse_detail_payload(payload, ref_url=ref.url)
    assert "黄仁勋" in detail.title
    assert len(detail.content_text) > 500
    assert detail.published_at is not None
    assert len(detail.images) >= 1
    assert detail.theme == "宏观财经"
