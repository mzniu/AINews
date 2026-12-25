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


@pytest.fixture(autouse=True)
def _clear_service_key_cache():
    from services.wechat_channels_download import settings as download_settings

    download_settings.get_service_api_keys.cache_clear()
    yield
    download_settings.get_service_api_keys.cache_clear()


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


def test_channel_radar_detail_download_uses_fresh_media_and_caches_only_safe_metadata(
    monkeypatch, tmp_path
):
    from services.wechat_channels_download import service
    from services.wechat_channels_download.tokens import DownloadToken

    cache_dir = tmp_path / "radar-cache"
    monkeypatch.setattr(service, "get_cache_dir", lambda: cache_dir)
    monkeypatch.setattr(service, "_download_media", lambda url, **kwargs: b"encrypted-payload")
    monkeypatch.setattr(
        service,
        "decrypt_wechat_channels_video",
        lambda encrypted, decode_key: b"\x00\x00\x00\x18ftypmp42-decrypted",
    )

    path, meta = service.prepare_download_for_detail(
        {
            "id": "14941130915890399732",
            "title": "sample clip",
            "media": {
                "full_url": "https://finder.video.qq.com/123/media.mp4?token=temporary",
                "decode_key": "temporary-decode-key",
                "cover_url": "https://mmvideo.qpic.cn/cover/1.jpg",
            },
        },
        source_key="observation-123",
    )

    assert path.is_file()
    assert path.read_bytes().startswith(b"\x00\x00\x00\x18ftypmp42")
    assert meta["title"] == "sample clip"
    assert meta["object_id"] == "14941130915890399732"
    assert "decode_key" not in str(meta)
    assert "temporary" not in str(meta)

    cached = service.cached_download_link_for_source("observation-123")
    assert cached is not None
    assert cached["cached"] is True
    assert cached["download_url"].startswith("/api/wechat-channels/files/")
    token = cached["download_url"].rsplit("/", 1)[-1]
    assert DownloadToken.decode(token).file_id == path.stem


def test_channel_radar_detail_download_rejects_untrusted_media_host(monkeypatch, tmp_path):
    from services.wechat_channels_download import service

    monkeypatch.setattr(service, "get_cache_dir", lambda: tmp_path / "cache")
    with pytest.raises(service.WechatChannelsDownloadError, match="受信任"):
        service.prepare_download_for_detail(
            {
                "title": "sample clip",
                "media": {
                    "full_url": "https://127.0.0.1/metadata",
                    "decode_key": "key",
                },
            },
            source_key="observation-unsafe",
        )


def test_channel_radar_detail_download_upgrades_trusted_http_media_url(monkeypatch, tmp_path):
    from services.wechat_channels_download import service

    seen = {}
    monkeypatch.setattr(service, "get_cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(
        service,
        "_download_media",
        lambda url, **kwargs: seen.update(url=url, validator=kwargs["url_validator"]) or b"encrypted",
    )
    monkeypatch.setattr(
        service,
        "decrypt_wechat_channels_video",
        lambda encrypted, decode_key: b"\x00\x00\x00\x18ftypmp42-decrypted",
    )

    service.prepare_download_for_detail(
        {
            "title": "sample clip",
            "media": {
                "full_url": "http://finder.video.qq.com/123/media.mp4?token=temporary",
                "decode_key": "temporary-decode-key",
            },
        },
        source_key="observation-http-cdn",
    )

    assert seen["url"] == "https://finder.video.qq.com/123/media.mp4?token=temporary"
    assert seen["validator"](seen["url"])


def test_media_url_rejection_error_and_log_omit_path_query_and_token(tmp_path, monkeypatch):
    import io

    from loguru import logger

    from services.wechat_channels_download import service

    monkeypatch.setattr(service, "get_cache_dir", lambda: tmp_path / "cache")
    sink = io.StringIO()
    handler_id = logger.add(sink, level="DEBUG", format="{message}")
    try:
        with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
            service.prepare_download_for_detail(
                {
                    "title": "sample clip",
                    "media": {
                        "full_url": "https://127.0.0.1/secret-path/media.mp4?token=super-secret-token",
                        "decode_key": "super-secret-decode-key",
                    },
                },
                source_key="observation-untrusted-redaction",
            )
    finally:
        logger.remove(handler_id)

    message = str(excinfo.value)
    assert excinfo.value.code == "media_url_rejected"
    for payload in (message, sink.getvalue()):
        assert "super-secret-token" not in payload
        assert "super-secret-decode-key" not in payload
        assert "secret-path" not in payload
    assert "127.0.0.1" in message


def test_media_download_network_error_omits_url_and_token(tmp_path, monkeypatch):
    import io

    import requests
    from loguru import logger

    from services.wechat_channels_download import service

    monkeypatch.setattr(service, "get_cache_dir", lambda: tmp_path / "cache")

    def fail_get(url, **kwargs):
        raise requests.ConnectionError(f"failed to reach {url}")

    monkeypatch.setattr(service.requests, "get", fail_get)
    sink = io.StringIO()
    handler_id = logger.add(sink, level="DEBUG", format="{message}")
    try:
        with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
            service.prepare_download_for_detail(
                {
                    "title": "sample clip",
                    "media": {
                        "full_url": "https://finder.video.qq.com/123/media.mp4?token=super-secret-token",
                        "decode_key": "super-secret-decode-key",
                    },
                },
                source_key="observation-network-redaction",
            )
    finally:
        logger.remove(handler_id)

    assert excinfo.value.code == "download_failed"
    for payload in (str(excinfo.value), sink.getvalue()):
        assert "super-secret-token" not in payload
        assert "super-secret-decode-key" not in payload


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
