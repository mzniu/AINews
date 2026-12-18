"""Tests for ingestion image downloader."""
from __future__ import annotations

from unittest.mock import patch

from services.ingestion.asset_downloader import _fetch_image_bytes
from services.ingestion.asset_downloader import (
    _referer_candidates,
    is_wechat_cdn_url,
    is_wechat_hotlink_placeholder,
)


def test_is_wechat_cdn_url():
    assert is_wechat_cdn_url("https://mmbiz.qpic.cn/sz_mmbiz_jpg/abc/0?wx_fmt=jpeg")
    assert not is_wechat_cdn_url("https://static.leiphone.com/uploads/new/images/foo.jpg")


def test_referer_candidates_prefers_wechat_for_mmbiz():
    refs = _referer_candidates(
        "https://mmbiz.qpic.cn/sz_mmbiz_jpg/abc/0?wx_fmt=jpeg",
        "https://www.qbitai.com/article/1",
    )
    assert refs[0] == "https://mp.weixin.qq.com/"
    assert "https://www.qbitai.com/article/1" in refs


def test_placeholder_detection_by_utf8_marker():
    content = "此图片来自微信公众平台".encode("utf-8") + b"\x00" * 100
    assert is_wechat_hotlink_placeholder(content)


def test_fetch_image_bytes_preserves_chunks_content_type_and_limit_result():
    class Response:
        headers = {"content-type": "image/webp"}

        def __init__(self, chunks):
            self.chunks = chunks

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            assert chunk_size == 8192
            yield from self.chunks

    with patch(
        "services.ingestion.http_client._send",
        return_value=Response([b"ab", b"", b"cde"]),
    ):
        content, content_type, error = _fetch_image_bytes(
            None,
            "https://example.test/image.webp",
            headers={},
            max_bytes=5,
        )
    assert (content, content_type, error) == (b"abcde", "image/webp", "")

    with patch(
        "services.ingestion.http_client._send",
        return_value=Response([b"abcd", b"ef"]),
    ):
        result = _fetch_image_bytes(
            None,
            "https://example.test/image.webp",
            headers={},
            max_bytes=5,
        )
    assert result == (None, None, "image_too_large")


def test_fetch_image_bytes_empty_response_is_unchanged():
    class EmptyResponse:
        headers = {"content-type": "image/png"}

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield b""

    with patch(
        "services.ingestion.http_client._send",
        return_value=EmptyResponse(),
    ):
        result = _fetch_image_bytes(
            None,
            "https://example.test/empty.png",
            headers={},
            max_bytes=1,
        )
    assert result == (None, None, "empty_response")
