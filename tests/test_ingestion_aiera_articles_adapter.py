"""Aiera 启示录 WP REST adapter fixture tests."""
from __future__ import annotations

import json
from pathlib import Path

from services.ingestion.adapters.aiera_articles import AieraArticlesAdapter

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "aiera"


def _adapter() -> AieraArticlesAdapter:
    return AieraArticlesAdapter(
        source_id="aiera_articles",
        base_url="https://aiera.com.cn",
        list_referer="https://aiera.com.cn/wp-json/wp/v2/posts",
    )


def test_parse_list_canonical_url_cover_and_body():
    payload = json.loads((FIXTURE_DIR / "posts.json").read_text(encoding="utf-8"))
    items = _adapter().parse_list_payload(payload)
    assert len(items) == 2
    first = items[0]
    assert first.url == "https://aiera.com.cn/asi-post.html?id=118075"
    assert first.title == "Grok 全自动买乐高"
    assert first.cover_image_url == "https://aiera.com.cn/wp-content/uploads/2026/10/cover.webp"
    assert first.published_at is not None
    assert first.published_at.hour == 9
    assert "content_html" in first.extra

    short = items[1]
    assert short.url == "https://aiera.com.cn/asi-post.html?id=118076"
    assert short.title == "大模型"
    assert short.cover_image_url == "https://aiera.com.cn/wp-content/uploads/2026/10/first.webp"


def test_fetch_detail_uses_list_payload_without_network(monkeypatch):
    payload = json.loads((FIXTURE_DIR / "posts.json").read_text(encoding="utf-8"))
    adapter = _adapter()

    def boom(*_args, **_kwargs):
        raise AssertionError("should not hit network")

    monkeypatch.setattr("services.ingestion.adapters.aiera_articles.get_text", boom)
    ref = adapter.parse_list_payload(payload)[0]
    detail = adapter.fetch_detail(ref)
    assert "正文开篇" in detail.content_text
    assert "正文结尾" in detail.content_text
    assert "https://aiera.com.cn/wp-content/uploads/2026/10/body.webp" in detail.images
    assert detail.cover_image_url == "https://aiera.com.cn/wp-content/uploads/2026/10/cover.webp"
    assert detail.theme == "AI"
    assert "新智元" in detail.keywords


def test_short_chinese_title_is_kept():
    payload = json.loads((FIXTURE_DIR / "posts.json").read_text(encoding="utf-8"))
    titles = {row.title for row in _adapter().parse_list_payload(payload)}
    assert "大模型" in titles


def test_fetch_list_payload_builds_embed_query(monkeypatch):
    adapter = _adapter()
    captured: list[str] = []

    def fake_get_text(url: str, **_: object) -> str:
        captured.append(url)
        return (FIXTURE_DIR / "posts.json").read_text(encoding="utf-8")

    monkeypatch.setattr("services.ingestion.adapters.aiera_articles.get_text", fake_get_text)
    adapter.discover_list("https://aiera.com.cn/wp-json/wp/v2/posts?page=2")
    assert captured
    url = captured[0]
    assert "_embed=wp:featuredmedia" in url
    assert "_embedded" in url
    assert "page=2" in url
    assert "per_page=20" in url
