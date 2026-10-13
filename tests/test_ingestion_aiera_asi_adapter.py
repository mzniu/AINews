"""Aiera 秒追 adapter fixture tests."""
from __future__ import annotations

from pathlib import Path

from services.ingestion.adapters.aiera_asi import AieraAsiAdapter
from services.ingestion.adapters.base import ArticleRef

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "aiera"


def _adapter() -> AieraAsiAdapter:
    return AieraAsiAdapter(
        source_id="aiera_asi",
        base_url="https://aiera.com.cn",
        list_referer="https://aiera.com.cn/feed.json",
    )


def _patch_http(monkeypatch, *, feed: str, interactions: str | Exception):
    requested: list[str] = []

    def fake_get_text(url: str, **_: object) -> str:
        requested.append(url)
        if "interactions" in url:
            if isinstance(interactions, Exception):
                raise interactions
            return interactions
        if url.endswith("feed.json") or "feed.json" in url:
            return feed
        raise AssertionError(f"unexpected url {url}")

    monkeypatch.setattr("services.ingestion.adapters.aiera_asi.get_text", fake_get_text)
    return requested


def test_parse_feed_newer_first_maps_url_images_and_heat(monkeypatch):
    feed = (FIXTURE_DIR / "feed.json").read_text(encoding="utf-8")
    heat = (FIXTURE_DIR / "interactions.json").read_text(encoding="utf-8")
    _patch_http(monkeypatch, feed=feed, interactions=heat)
    adapter = _adapter()
    items = adapter.discover_list("https://aiera.com.cn/feed.json")
    assert [row.url for row in items] == [
        "https://aiera.com.cn/asi-item.html?id=full1",
        "https://aiera.com.cn/asi-item.html?id=empty1",
    ]
    full = items[0]
    assert full.title == "Grok 全自动买乐高"
    assert full.view_count == 3375
    assert full.published_at is not None
    assert (full.published_at.year, full.published_at.month, full.published_at.day) == (2026, 10, 11)
    assert full.published_at.hour == 17
    assert full.published_at.minute == 28
    assert full.cover_image_url == "https://aiera.com.cn/asi-preview/lego.webp"
    assert "https://aiera.com.cn/asi-preview/lego.webp" in (full.extra.get("images") or [])
    assert "正文段落一" in str(full.extra.get("content_text") or "")

    empty = items[1]
    assert empty.view_count is None
    assert empty.title == "空正文聚合条只有摘要"
    assert "只有摘要第一段" in str(empty.extra.get("content_text") or "")

    detail = adapter.fetch_detail(full)
    assert detail.view_count == 3375
    assert "正文段落一" in detail.content_text
    assert detail.images == ["https://aiera.com.cn/asi-preview/lego.webp"]
    assert detail.cover_image_url == "https://aiera.com.cn/asi-preview/lego.webp"


def test_empty_body_still_ingested_from_summary(monkeypatch):
    feed = (FIXTURE_DIR / "feed.json").read_text(encoding="utf-8")
    heat = (FIXTURE_DIR / "interactions.json").read_text(encoding="utf-8")
    _patch_http(monkeypatch, feed=feed, interactions=heat)
    items = _adapter().discover_list("https://aiera.com.cn/feed.json")
    empty = next(row for row in items if "empty1" in row.url)
    detail = _adapter().fetch_detail(empty)
    assert "只有摘要第一段" in detail.content_text
    assert "第二段" in detail.content_text
    assert detail.images == []


def test_interactions_error_keeps_list_without_view_count(monkeypatch):
    feed = (FIXTURE_DIR / "feed.json").read_text(encoding="utf-8")
    requested = _patch_http(monkeypatch, feed=feed, interactions=RuntimeError("heat down"))
    items = _adapter().discover_list("https://aiera.com.cn/feed.json")
    assert len(items) == 2
    assert all(row.view_count is None for row in items)
    assert any("interactions" in url for url in requested)


def test_fetch_detail_by_url_uses_feed_not_html(monkeypatch):
    feed = (FIXTURE_DIR / "feed.json").read_text(encoding="utf-8")
    heat = (FIXTURE_DIR / "interactions.json").read_text(encoding="utf-8")
    requested = _patch_http(monkeypatch, feed=feed, interactions=heat)
    adapter = _adapter()
    ref = ArticleRef(url="https://aiera.com.cn/asi-item.html?id=full1", title="")
    detail = adapter.fetch_detail(ref)
    assert detail.view_count == 3375
    assert "正文段落一" in detail.content_text
    assert any("feed.json" in url for url in requested)
    assert not any("asi-item.html" in url for url in requested)


def test_parse_feed_skips_missing_title():
    adapter = _adapter()
    items = adapter.parse_feed(
        {"x": {"d": ["no title"], "ymd": "2026-10-11", "hm": "01:00"}},
        heats={},
    )
    assert items == []
