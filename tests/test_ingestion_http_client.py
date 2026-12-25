"""Ingestion HTTP client falls back to a direct connection when a proxy breaks TLS."""
from __future__ import annotations

import requests

from services.ingestion.http_client import post_json


class _Response:
    def raise_for_status(self) -> None:
        return None


def test_post_json_retries_direct_after_proxy_cert_failure(monkeypatch):
    calls: list[dict | None] = []

    def fake_request(method, url, **kwargs):
        calls.append(kwargs.get("proxies"))
        if not kwargs.get("proxies"):
            raise requests.exceptions.SSLError(
                "certificate verify failed: unable to get local issuer certificate"
            )
        return _Response()

    monkeypatch.setattr(
        "services.ingestion.http_client.get_ingestion_http_session",
        lambda: type("S", (), {"request": staticmethod(fake_request)})(),
    )

    response = post_json("https://i.news.qq.com/web_feed/getPCList", json={})

    assert isinstance(response, _Response)
    assert calls[0] is None
    assert calls[1]["https"] is None
    assert calls[1]["http"] is None
