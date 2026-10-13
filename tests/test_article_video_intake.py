"""Embedded article video URL extraction and frame intake."""
from __future__ import annotations

from pathlib import Path

from services.ingestion.article_video_intake import extract_video_urls_from_html


def test_extract_video_urls_from_sina_fixture():
    html = (Path(__file__).resolve().parent / "fixtures" / "sina" / "detail_k_sina.html").read_text(
        encoding="utf-8"
    )
    urls = extract_video_urls_from_html(html)
    assert urls
    assert any("weibocdn.com" in u and ".mp4" in u for u in urls)
