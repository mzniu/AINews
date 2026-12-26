"""Regression coverage for the Channel Radar pilot settings and credentials."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api.routes import channel_radar_routes
import services.channel_radar.secret_store as secret_store
import services.channel_radar.settings as settings


class _FakeQuery:
    def filter(self, *args):
        return self

    def order_by(self, *args):
        return self

    def first(self):
        return None

    def scalar(self):
        return 0


class _FakeSession:
    def query(self, *args):
        return _FakeQuery()

    def commit(self) -> None:
        pass


@pytest.fixture
def radar_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "LOCAL_PATH", tmp_path / "channel_radar.local.yaml")
    monkeypatch.setattr(secret_store, "SECRET_PATH", tmp_path / "channel_radar.secrets.bin")
    monkeypatch.delenv("TIKHUB_API_KEY", raising=False)
    monkeypatch.delenv("ANYDATA_API_KEY", raising=False)
    if os.name != "nt":
        from cryptography.fernet import Fernet

        monkeypatch.setenv("CHANNEL_RADAR_SECRET_KEY", Fernet.generate_key().decode("ascii"))

    app = FastAPI()
    app.include_router(channel_radar_routes.router)
    app.dependency_overrides[channel_radar_routes.get_db] = _FakeSession
    monkeypatch.setattr(channel_radar_routes.service, "cancel_pending_runs", lambda *args, **kwargs: None)
    return TestClient(app)


def _settings_payload(api_key: str, *, clear: bool = False) -> dict:
    return {
        "enabled": True,
        "schedule_cron": "0 8,14,20 * * *",
        "request_timeout_sec": 25,
        "providers": {
            "tikhub": {
                "enabled": not clear,
                "max_daily_calls": 60,
                "max_daily_spend_usd": 1,
                "estimated_unit_cost_usd": 0.01,
                "api_key": api_key,
                "clear_api_key": clear,
            }
        },
    }


def test_settings_api_saves_key_encrypted_and_never_returns_it(
    radar_client: TestClient,
) -> None:
    token = "radar-test-secret-7a91c"

    response = radar_client.put("/api/channel-radar/pilot/settings", json=_settings_payload(token))
    assert response.status_code == 200, response.text
    assert response.json()["providers"]["tikhub"]["credential_configured"] is True
    assert response.json()["providers"]["tikhub"]["credential_source"] == "secure_store"
    assert secret_store.get_provider_api_key("tikhub") == token

    secret_file = secret_store.SECRET_PATH.read_bytes()
    assert token.encode("utf-8") not in secret_file
    assert token not in settings.LOCAL_PATH.read_text(encoding="utf-8")

    settings_response = radar_client.get("/api/channel-radar/pilot/settings")
    providers_response = radar_client.get("/api/channel-radar/pilot/providers")
    assert settings_response.status_code == 200
    assert providers_response.status_code == 200
    assert token not in settings_response.text
    assert token not in providers_response.text


def test_settings_api_can_clear_the_locally_saved_key(radar_client: TestClient) -> None:
    token = "radar-test-secret-clear-13bd"
    saved = radar_client.put("/api/channel-radar/pilot/settings", json=_settings_payload(token))
    assert saved.status_code == 200, saved.text
    assert secret_store.SECRET_PATH.is_file()

    cleared = radar_client.put(
        "/api/channel-radar/pilot/settings", json=_settings_payload("", clear=True)
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["providers"]["tikhub"]["credential_configured"] is False
    assert not secret_store.SECRET_PATH.exists()
    assert token not in cleared.text


def test_environment_key_takes_precedence_over_the_page_key(
    radar_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    page_token = "radar-page-secret-4c02"
    env_token = "radar-env-secret-929f"
    monkeypatch.setenv("TIKHUB_API_KEY", env_token)

    response = radar_client.put(
        "/api/channel-radar/pilot/settings", json=_settings_payload(page_token)
    )
    assert response.status_code == 200, response.text
    assert response.json()["providers"]["tikhub"]["credential_source"] == "environment"
    assert secret_store.get_provider_api_key("tikhub") == env_token
    assert page_token not in response.text
    assert env_token not in response.text


def test_settings_ui_has_a_masked_key_input_and_clears_it_after_save() -> None:
    root = Path(__file__).resolve().parents[1]
    script = (root / "static/js/channel_radar_pilot.js").read_text(encoding="utf-8")
    field = '<input class="form-control" data-provider-api-key type="password"'
    assert field in script
    input_markup = script.split(field, 1)[1].split('"></label>', 1)[0]
    assert "value=" not in input_markup
    assert "data-provider-clear" in script
    assert "api_key: apiKey" in script
    assert "input.value = '';" in script


def test_observation_ui_offers_manual_tikhub_detail_fetch() -> None:
    root = Path(__file__).resolve().parents[1]
    script = (root / "static/js/channel_radar_pilot.js").read_text(encoding="utf-8")
    assert "data-fetch-detail" in script
    assert "/fetch-detail" in script
    assert "data-download-video" in script
    assert "/download'" in script
    assert "download_url" in script
    assert "queued.cached" in script


def test_channel_radar_page_route_serves_the_key_settings_ui() -> None:
    from web_server import app

    response = TestClient(app).get("/channel-radar")
    assert response.status_code == 200
    assert 'id="settingsOpenBtn"' in response.text
    assert "channel_radar_pilot.js?v=20261226-review" in response.text
    assert 'data-panel="fetched"' in response.text
    assert 'id="reviewFilters"' in response.text
    assert 'id="downloadProgress"' in response.text
    assert 'id="downloadProgressBar"' in response.text
    assert 'id="keystreamStatus"' in response.text


def test_providers_api_exposes_keystream_diagnostics(
    radar_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WECHAT_CHANNELS_KEYSTREAM_MODE", raising=False)
    monkeypatch.delenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", raising=False)
    monkeypatch.delenv("WECHAT_CHANNELS_WASM_DIR", raising=False)
    response = radar_client.get("/api/channel-radar/pilot/providers")
    assert response.status_code == 200, response.text
    body = response.json()
    keystream = body["keystream"]
    assert isinstance(keystream, dict)
    assert keystream["mode"] in {"auto", "local_wasm", "sidecar", "python"}
    assert "effective_mode" in keystream
    assert isinstance(keystream["wasm_assets_ready"], bool)
    assert isinstance(keystream["playwright_importable"], bool)
    assert "sidecar_configured" in keystream


def test_settings_ui_renders_readonly_keystream_status() -> None:
    root = Path(__file__).resolve().parents[1]
    script = (root / "static/js/channel_radar_pilot.js").read_text(encoding="utf-8")
    assert "renderKeystreamStatus" in script
    assert "state.keystream = values[1].keystream" in script
    assert "解密：本地官方 WASM（就绪）" in script
    assert "解密未就绪" in script
    assert "status.sidecar_configured" in script
    assert "缓存文件已失效或被清理" in script


def test_download_ui_mentions_billing_and_offers_redownload_when_cache_missing() -> None:
    root = Path(__file__).resolve().parents[1]
    script = (root / "static/js/channel_radar_pilot.js").read_text(encoding="utf-8")
    assert "下载会调用一次 TikHub 详情（计费），缓存有效期内重下免费" in script
    assert "data-redownload-observation" in script
    assert "重新下载" in script

