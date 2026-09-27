from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _load_router():
    root = Path(__file__).resolve().parents[1]
    path = root / "api" / "routes" / "wechat_channels_download_routes.py"
    spec = importlib.util.spec_from_file_location("wechat_channels_download_routes", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod.router


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_DOWNLOAD_API_KEY", "test-service-key")
    monkeypatch.delenv("WECHAT_CHANNELS_DOWNLOAD_API_KEYS", raising=False)
    app = FastAPI()
    app.include_router(_load_router())
    return TestClient(app)


def test_resolve_requires_api_key(client):
    resp = client.get(
        "/api/wechat-channels/resolve",
        params={"url": "https://weixin.qq.com/sph/AbCdEf"},
    )
    assert resp.status_code == 401


def test_resolve_rejects_invalid_share_url(client):
    resp = client.get(
        "/api/wechat-channels/resolve",
        params={"url": "https://example.com/video", "key": "test-service-key"},
    )
    assert resp.status_code == 400


def test_download_token_roundtrip(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_DOWNLOAD_API_KEY", "signing-secret")
    from services.wechat_channels_download.tokens import DownloadToken, issue_download_token

    token = issue_download_token("abc123def4567890abcdef12")
    encoded = token.encode()
    parsed = DownloadToken.decode(encoded)
    assert parsed.file_id == token.file_id


def test_xor_decrypt_prefix():
    from services.wechat_channels_download.decrypt import is_likely_mp4, xor_decrypt_prefix

    encrypted = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 20
    keystream = b"\x00" * 8 + b"\x00" * 20
    out = xor_decrypt_prefix(encrypted, keystream)
    assert is_likely_mp4(out)


def test_resolve_success_returns_download_url(client, monkeypatch, tmp_path):
    monkeypatch.setenv("TIKHUB_API_KEY", "tikhub-test")

    video_path = tmp_path / "abc123def4567890abcdef12.mp4"
    video_path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    meta = {
        "title": "demo",
        "file_size": video_path.stat().st_size,
        "filename": "demo.mp4",
        "cached_at": 9999999999,
    }

    def fake_prepare(share_url: str):
        return video_path, meta

    def fake_cache(share_url: str):
        return video_path, meta

    monkeypatch.setattr(
        "services.wechat_channels_download.service.prepare_download_for_share_url",
        fake_prepare,
    )
    monkeypatch.setattr(
        "services.wechat_channels_download.service._load_cached_file",
        fake_cache,
    )
    monkeypatch.setattr(
        "services.wechat_channels_download.service.cache_key_for_share_url",
        lambda _url: video_path.stem,
    )
    monkeypatch.setattr(
        "services.wechat_channels_download.service.get_cache_dir",
        lambda: tmp_path,
    )

    resp = client.get(
        "/api/wechat-channels/resolve",
        params={
            "url": "https://weixin.qq.com/sph/AbCdEf",
            "key": "test-service-key",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is True
    assert body["download_url"].startswith("http://testserver/api/wechat-channels/files/")
