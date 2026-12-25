from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import threading
from pathlib import Path

import pytest

from services.wechat_channels_download import keystream
from services.wechat_channels_download.keystream import (
    KeystreamUnavailableError,
    _WasmKeystreamRunner,
    get_effective_keystream_mode,
    get_keystream,
    get_keystream_mode,
    get_keystream_status,
)
from services.wechat_channels_download.settings import KEYSTREAM_SIZE

FULL_KEYSTREAM = b"\x5a" * KEYSTREAM_SIZE
DECODE_KEY = "2136343393"
KEYSTREAM_BASELINE_SHA256 = "49b96d6fc75ba5215fbb773ce98f6b20f6441a7ac40abc9582b1e42c5f3cd9d8"
FIXTURE = Path(__file__).parent / "fixtures" / "wechat_channels" / "wx_encrypted_prefix.bin"


@pytest.fixture(autouse=True)
def _clean_keystream_env(monkeypatch):
    for name in (
        "WECHAT_CHANNELS_KEYSTREAM_MODE",
        "WECHAT_CHANNELS_KEYSTREAM_API_URL",
        "WECHAT_CHANNELS_WASM_DIR",
    ):
        monkeypatch.delenv(name, raising=False)
    yield
    keystream.shutdown_runner()


# ---------------------------------------------------------------------------
# Mode selection
# ---------------------------------------------------------------------------


def test_keystream_mode_defaults_to_auto_selecting_by_sidecar_url(monkeypatch):
    assert get_keystream_mode() == "auto"
    assert get_effective_keystream_mode() == "local_wasm"
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", "http://127.0.0.1:3000")
    assert get_effective_keystream_mode() == "sidecar"


def test_keystream_mode_explicit_override(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", " LOCAL_WASM ")
    assert get_keystream_mode() == "local_wasm"
    assert get_effective_keystream_mode() == "local_wasm"


def test_unknown_keystream_mode_raises(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "bogus")
    with pytest.raises(KeystreamUnavailableError, match="合法取值"):
        get_keystream_mode()


def test_keystream_unavailable_is_a_decrypt_error_subclass():
    from services.wechat_channels_download.errors import WechatChannelsDecryptError

    assert issubclass(KeystreamUnavailableError, WechatChannelsDecryptError)
    assert KeystreamUnavailableError.code == "keystream_unavailable"
    assert WechatChannelsDecryptError.code == "decrypt_failed"


def test_local_wasm_failure_does_not_fall_back_to_python(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "local_wasm")

    class FailingRunner:
        def generate(self, key, **kwargs):
            raise KeystreamUnavailableError("browser unavailable")

    monkeypatch.setattr(keystream, "_get_runner", lambda: FailingRunner())

    from services.wechat_channels_download import isaac64

    def _boom(*args, **kwargs):
        raise AssertionError("python fallback must not run")

    monkeypatch.setattr(isaac64.Isaac64, "generate_keystream", _boom)
    with pytest.raises(KeystreamUnavailableError, match="browser unavailable"):
        get_keystream(DECODE_KEY)


def test_sidecar_failure_does_not_fall_back_to_local_wasm(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "sidecar")
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", "http://127.0.0.1:3000")

    def _sidecar_fail(*args, **kwargs):
        raise KeystreamUnavailableError("sidecar down")

    def _local_must_not_run():
        raise AssertionError("local_wasm must not run")

    monkeypatch.setattr(keystream, "fetch_keystream_from_sidecar", _sidecar_fail)
    monkeypatch.setattr(keystream, "_get_runner", _local_must_not_run)
    with pytest.raises(KeystreamUnavailableError, match="sidecar down"):
        get_keystream(DECODE_KEY)


@pytest.mark.parametrize(
    "bad_stream",
    [FULL_KEYSTREAM[:-1], FULL_KEYSTREAM + b"\x00", b"short"],
    ids=["too-short", "too-long", "tiny"],
)
def test_keystream_length_must_equal_exactly_never_truncate_or_pad(monkeypatch, bad_stream):
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "sidecar")
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", "http://127.0.0.1:3000")
    monkeypatch.setattr(keystream, "fetch_keystream_from_sidecar", lambda *a, **k: bad_stream)
    with pytest.raises(KeystreamUnavailableError, match="长度异常"):
        get_keystream(DECODE_KEY)


def test_python_mode_logs_warning_and_validates_length(monkeypatch):
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "python")
    messages: list[str] = []
    sink_id = keystream.logger.add(lambda message: messages.append(str(message)), level="WARNING")
    try:
        stream = get_keystream(DECODE_KEY)
    finally:
        keystream.logger.remove(sink_id)
    assert len(stream) == KEYSTREAM_SIZE
    assert any("python" in message.lower() for message in messages)


# ---------------------------------------------------------------------------
# Payload parsing & sidecar compatibility
# ---------------------------------------------------------------------------


def test_parse_keystream_payload_supports_hex_base64_list_and_dict():
    raw = bytes(range(256)) * 4
    assert keystream._parse_keystream_payload(raw.hex()) == raw
    assert keystream._parse_keystream_payload(base64.b64encode(raw).decode("ascii")) == raw
    assert keystream._parse_keystream_payload(list(raw)) == raw
    assert keystream._parse_keystream_payload({"keystream": raw.hex()}) == raw
    assert keystream._parse_keystream_payload(
        {"keystream_base64": base64.b64encode(raw).decode("ascii")}
    ) == raw
    assert keystream._parse_keystream_payload("") is None
    assert keystream._parse_keystream_payload("not-valid-***") is None


class _FakeResponse:
    def __init__(self, status_code: int = 200, *, payload=None, content: bytes = b""):
        self.status_code = status_code
        self._payload = payload
        self.content = content
        self.text = content.decode("utf-8", "replace")

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _FakeSession:
    def __init__(self, responses):
        self._responses = list(responses)
        self.bodies: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def post(self, url, json=None, timeout=None):
        self.bodies.append(json)
        assert url.endswith("/api/keystream")
        return self._responses.pop(0)


def test_sidecar_fetch_tries_both_body_keys_and_parses_payload(monkeypatch):
    session = _FakeSession(
        [
            _FakeResponse(400, content=b"bad request"),
            _FakeResponse(200, payload={"keystream": FULL_KEYSTREAM.hex()}),
        ]
    )
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", "http://127.0.0.1:3000")
    monkeypatch.setattr(keystream.requests, "Session", lambda: session)

    result = keystream.fetch_keystream_from_sidecar(DECODE_KEY)
    assert result == FULL_KEYSTREAM
    assert session.bodies == [{"decode_key": DECODE_KEY}, {"decodeKey": DECODE_KEY}]


def test_sidecar_fetch_failure_raises_without_echoing_response_body(monkeypatch):
    secret_body = f"echoed key: {DECODE_KEY}".encode("utf-8")
    session = _FakeSession([_FakeResponse(500, content=secret_body)] * 2)
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", "http://127.0.0.1:3000")
    monkeypatch.setattr(keystream.requests, "Session", lambda: session)
    with pytest.raises(KeystreamUnavailableError, match="密钥流服务调用失败") as excinfo:
        keystream.fetch_keystream_from_sidecar(DECODE_KEY)
    assert DECODE_KEY not in str(excinfo.value)


# ---------------------------------------------------------------------------
# Dedicated worker thread model & timeout recovery
# ---------------------------------------------------------------------------


def test_runner_executes_in_one_dedicated_worker_thread(monkeypatch):
    monkeypatch.setattr(keystream, "ensure_wasm_assets", lambda: Path("."))
    worker_ids: list[int] = []

    class FakeSession:
        def generate(self, key: str, deadline: float) -> bytes:
            worker_ids.append(threading.get_ident())
            return FULL_KEYSTREAM

        def close(self) -> None:
            return None

    monkeypatch.setattr(keystream, "_WasmSession", FakeSession)
    runner = _WasmKeystreamRunner()
    caller_ids: list[int] = []
    try:
        def caller() -> None:
            caller_ids.append(threading.get_ident())
            assert runner.generate("key") == FULL_KEYSTREAM

        threads = [threading.Thread(target=caller) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert len(worker_ids) == 2
        assert len(set(worker_ids)) == 1
        assert worker_ids[0] not in caller_ids
    finally:
        runner.shutdown()


def test_runner_recovers_after_timeout_in_new_generation(monkeypatch):
    monkeypatch.setattr(keystream, "ensure_wasm_assets", lambda: Path("."))
    release = threading.Event()
    sessions: list[object] = []

    class FakeSession:
        def __init__(self) -> None:
            self.index = len(sessions)
            sessions.append(self)

        def generate(self, key: str, deadline: float) -> bytes:
            if self.index == 0:
                release.wait(timeout=5)
            return FULL_KEYSTREAM

        def close(self) -> None:
            return None

    monkeypatch.setattr(keystream, "_WasmSession", FakeSession)
    runner = _WasmKeystreamRunner()
    try:
        with pytest.raises(KeystreamUnavailableError, match="超时"):
            runner.generate("key", timeout=0.2)
        assert runner.generate("key", timeout=5) == FULL_KEYSTREAM
        assert len(sessions) == 2
    finally:
        release.set()
        runner.shutdown()


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "not-a-dict",
        {"size": KEYSTREAM_SIZE, "base64": "@@@not-base64@@@"},
        {"size": KEYSTREAM_SIZE - 1, "base64": base64.b64encode(FULL_KEYSTREAM).decode()},
        {"size": KEYSTREAM_SIZE, "base64": base64.b64encode(b"short").decode()},
        {"size": KEYSTREAM_SIZE, "base64": base64.b64encode(FULL_KEYSTREAM + b"x").decode()},
    ],
    ids=["none", "str", "bad-base64", "reported-short", "bytes-short", "bytes-long"],
)
def test_decode_result_rejects_bad_worker_payloads(payload):
    session = keystream._WasmSession()
    with pytest.raises(KeystreamUnavailableError):
        session._decode_result(payload)


# ---------------------------------------------------------------------------
# Asset resolution / sha256 pinning (scheme B)
# ---------------------------------------------------------------------------


class _FakeDownloadResponse:
    def __init__(self, content: bytes):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 1):
        yield self.content


def test_download_wasm_assets_verifies_sha256_and_writes_files(monkeypatch, tmp_path):
    fake_data = {"wasm_video_decode.js": b"loader", "wasm_video_decode.wasm": b"binary-wasm"}
    monkeypatch.setattr(
        keystream,
        "WASM_ASSETS",
        {name: hashlib.sha256(data).hexdigest() for name, data in fake_data.items()},
    )
    monkeypatch.setattr(
        keystream, "WASM_ASSET_SIZES", {name: len(data) for name, data in fake_data.items()}
    )
    monkeypatch.setattr(
        keystream.requests,
        "get",
        lambda url, **kwargs: _FakeDownloadResponse(fake_data[url.rsplit("/", 1)[-1]]),
    )

    dest = tmp_path / "wechat-decrypt"
    assert keystream._download_wasm_assets(dest) == dest
    for name, data in fake_data.items():
        assert (dest / name).read_bytes() == data


def test_download_wasm_assets_rejects_hash_mismatch(monkeypatch, tmp_path):
    monkeypatch.setattr(
        keystream,
        "WASM_ASSETS",
        {"wasm_video_decode.js": "0" * 64, "wasm_video_decode.wasm": "0" * 64},
    )
    monkeypatch.setattr(
        keystream, "WASM_ASSET_SIZES", {"wasm_video_decode.js": 6, "wasm_video_decode.wasm": 11}
    )
    monkeypatch.setattr(
        keystream.requests,
        "get",
        lambda url, **kwargs: _FakeDownloadResponse(b"tamper"),
    )

    dest = tmp_path / "wechat-decrypt"
    with pytest.raises(KeystreamUnavailableError, match="校验失败"):
        keystream._download_wasm_assets(dest)
    assert not (dest / "wasm_video_decode.js").exists()


def test_download_wasm_assets_rejects_oversized_payload(monkeypatch, tmp_path):
    monkeypatch.setattr(
        keystream,
        "WASM_ASSETS",
        {"wasm_video_decode.js": "0" * 64, "wasm_video_decode.wasm": "0" * 64},
    )
    monkeypatch.setattr(
        keystream, "WASM_ASSET_SIZES", {"wasm_video_decode.js": 3, "wasm_video_decode.wasm": 3}
    )
    monkeypatch.setattr(
        keystream.requests,
        "get",
        lambda url, **kwargs: _FakeDownloadResponse(b"way-too-large"),
    )

    dest = tmp_path / "wechat-decrypt"
    with pytest.raises(KeystreamUnavailableError, match="体积异常"):
        keystream._download_wasm_assets(dest)


def test_download_wasm_assets_wraps_cache_dir_oserror(monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file", encoding="utf-8")
    with pytest.raises(KeystreamUnavailableError, match="缓存目录"):
        keystream._download_wasm_assets(blocker / "nested")


def test_ensure_wasm_assets_honours_override_and_rejects_bad_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(
        keystream,
        "WASM_ASSETS",
        {"wasm_video_decode.js": "0" * 64, "wasm_video_decode.wasm": "0" * 64},
    )
    override = tmp_path / "override"
    override.mkdir()
    monkeypatch.setenv("WECHAT_CHANNELS_WASM_DIR", str(override))
    with pytest.raises(KeystreamUnavailableError, match="WECHAT_CHANNELS_WASM_DIR"):
        keystream.ensure_wasm_assets()


def test_status_validates_hashes_and_is_non_invasive(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache"
    static_dir = tmp_path / "static"
    worker = tmp_path / "worker.html"
    worker.write_text("worker", encoding="utf-8")
    monkeypatch.setattr(keystream, "get_wasm_cache_dir", lambda: cache_dir)
    monkeypatch.setattr(keystream, "get_wasm_static_dir", lambda: static_dir)
    monkeypatch.setattr(keystream, "get_worker_html_path", lambda: worker)
    monkeypatch.setattr(
        keystream,
        "WASM_ASSETS",
        {
            "wasm_video_decode.js": hashlib.sha256(b"js").hexdigest(),
            "wasm_video_decode.wasm": hashlib.sha256(b"wasm").hexdigest(),
        },
    )

    status = get_keystream_status()
    assert status["mode"] == "auto"
    assert status["effective_mode"] == "local_wasm"
    assert status["wasm_assets_ready"] is False
    assert status["sidecar_configured"] is False

    cache_dir.mkdir()
    (cache_dir / "wasm_video_decode.js").write_bytes(b"js")
    (cache_dir / "wasm_video_decode.wasm").write_bytes(b"wasm")
    status = get_keystream_status()
    assert status["wasm_assets_ready"] is True
    assert status["wasm_asset_dir"] == str(cache_dir)

    # Tampered bytes must not be reported ready.
    (cache_dir / "wasm_video_decode.js").write_bytes(b"tampered")
    status = get_keystream_status()
    assert status["wasm_assets_ready"] is False


# ---------------------------------------------------------------------------
# Route error mapping
# ---------------------------------------------------------------------------


def test_resolve_route_maps_keystream_unavailable_to_503(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    root = Path(__file__).resolve().parents[1]
    path = root / "api" / "routes" / "wechat_channels_download_routes.py"
    spec = importlib.util.spec_from_file_location("wechat_channels_download_routes_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    monkeypatch.setenv("WECHAT_CHANNELS_DOWNLOAD_API_KEY", "test-service-key")
    monkeypatch.delenv("WECHAT_CHANNELS_DOWNLOAD_API_KEYS", raising=False)
    from services.wechat_channels_download import settings as download_settings

    download_settings.get_service_api_keys.cache_clear()

    def _fail(*args, **kwargs):
        raise KeystreamUnavailableError("本地解密组件不可用")

    monkeypatch.setattr(module, "resolve_to_download_link", _fail)
    app = FastAPI()
    app.include_router(module.router)
    client = TestClient(app)
    try:
        resp = client.get(
            "/api/wechat-channels/resolve",
            params={"url": "https://weixin.qq.com/sph/AbCdEf", "key": "test-service-key"},
        )
    finally:
        download_settings.get_service_api_keys.cache_clear()
    assert resp.status_code == 503
    assert "本地解密组件不可用" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Real browser + official WASM integration (gated)
# ---------------------------------------------------------------------------


def _require_wasm() -> bool:
    return os.getenv("AINEWS_REQUIRE_WASM_TESTS", "").strip().lower() in {"1", "true", "yes", "on"}


@pytest.fixture(scope="module")
def wasm_assets_dir(tmp_path_factory):
    override = (os.getenv("WECHAT_CHANNELS_WASM_DIR") or "").strip()
    candidates = [Path(override)] if override else []
    candidates.extend([keystream.get_wasm_cache_dir(), keystream.get_wasm_static_dir()])
    for candidate in candidates:
        if keystream._assets_valid(candidate):
            return candidate

    target = tmp_path_factory.mktemp("wasm-assets")
    try:
        keystream._download_wasm_assets(target)
    except KeystreamUnavailableError as exc:
        if _require_wasm():
            pytest.fail(f"WASM assets unavailable: {exc}")
        pytest.skip(f"WASM assets unavailable: {exc}")
    return target


@pytest.fixture(scope="module")
def wasm_environment(wasm_assets_dir):
    if importlib.util.find_spec("playwright") is None:
        if _require_wasm():
            pytest.fail("playwright is not installed")
        pytest.skip("playwright is not installed")
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            executable = pw.chromium.executable_path
            if not Path(executable).exists():
                raise RuntimeError(f"chromium executable missing: {executable}")
    except Exception as exc:
        if _require_wasm():
            pytest.fail(f"Chromium unavailable: {exc}")
        pytest.skip(f"Chromium unavailable: {exc}")
    return wasm_assets_dir


def _enable_local_wasm(monkeypatch, asset_dir: Path) -> None:
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "local_wasm")
    monkeypatch.setenv("WECHAT_CHANNELS_WASM_DIR", str(asset_dir))


@pytest.mark.wasm_integration
def test_local_wasm_keystream_baseline_and_sample_decrypt(monkeypatch, wasm_environment):
    _enable_local_wasm(monkeypatch, wasm_environment)
    try:
        stream = get_keystream(DECODE_KEY)
    except KeystreamUnavailableError as exc:
        if _require_wasm():
            raise
        pytest.skip(f"local_wasm unavailable: {exc}")

    assert len(stream) == KEYSTREAM_SIZE
    assert hashlib.sha256(stream).hexdigest() == KEYSTREAM_BASELINE_SHA256

    from services.wechat_channels_download.decrypt import decrypt_wechat_channels_video

    encrypted = FIXTURE.read_bytes()
    assert len(encrypted) == KEYSTREAM_SIZE
    decrypted = decrypt_wechat_channels_video(encrypted, DECODE_KEY)
    assert decrypted[4:8] == b"ftyp"
    assert decrypted[:32].hex() == "000000206674797069736f6d0000020069736f6d69736f32617663316d703431"


@pytest.mark.wasm_integration
def test_decrypt_preserves_tail_beyond_keystream(monkeypatch, wasm_environment):
    _enable_local_wasm(monkeypatch, wasm_environment)
    from services.wechat_channels_download.decrypt import decrypt_wechat_channels_video

    prefix = FIXTURE.read_bytes()
    tail = bytes((i * 37 + 11) % 256 for i in range(131072))
    payload = prefix + tail
    try:
        decrypted = decrypt_wechat_channels_video(payload, DECODE_KEY)
    except KeystreamUnavailableError as exc:
        if _require_wasm():
            raise
        pytest.skip(f"local_wasm unavailable: {exc}")
    assert decrypted[4:8] == b"ftyp"
    assert len(decrypted) == len(payload)
    assert decrypted[-len(tail):] == tail


@pytest.mark.sidecar_integration
def test_real_sidecar_mode_matches_baseline_and_decrypts_sample(monkeypatch):
    sidecar_url = (os.getenv("AINEWS_SIDECAR_TEST_URL") or "").strip()
    if not sidecar_url:
        pytest.skip("set AINEWS_SIDECAR_TEST_URL to run the real sidecar regression")
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "sidecar")
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", sidecar_url)
    assert get_effective_keystream_mode() == "sidecar"

    stream = get_keystream(DECODE_KEY)
    assert len(stream) == KEYSTREAM_SIZE
    assert hashlib.sha256(stream).hexdigest() == KEYSTREAM_BASELINE_SHA256

    from services.wechat_channels_download.decrypt import decrypt_wechat_channels_video

    decrypted = decrypt_wechat_channels_video(FIXTURE.read_bytes(), DECODE_KEY)
    assert decrypted[4:8] == b"ftyp"
    assert decrypted[:32].hex() == "000000206674797069736f6d0000020069736f6d69736f32617663316d703431"
