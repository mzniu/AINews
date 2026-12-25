"""Keystream providers for WeChat Channels encrypted MP4.

Modes (``WECHAT_CHANNELS_KEYSTREAM_MODE``, default ``auto``):

- ``local_wasm``: official ``wasm_video_decode.js`` / ``.wasm`` executed in
  headless Chromium (Playwright) inside one dedicated worker thread.
- ``sidecar``: existing ``wechat-decrypt-api`` compatible HTTP service.
- ``auto``: use ``sidecar`` when ``WECHAT_CHANNELS_KEYSTREAM_API_URL`` is set,
  otherwise ``local_wasm``.
- ``python``: experimental pure-Python Isaac64, never selected implicitly.

There is no silent fallback between providers: whichever mode is selected must
succeed, otherwise ``KeystreamUnavailableError`` is raised.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests
from loguru import logger

from services.wechat_channels_download.errors import KeystreamUnavailableError
from services.wechat_channels_download.settings import KEYSTREAM_SIZE, get_keystream_api_base
from src.utils.config import Config

VALID_KEYSTREAM_MODES = ("auto", "local_wasm", "sidecar", "python")

# Official WeChat CDN (scheme B: downloaded on first use, never committed).
CDN_VERSION = "1.2.46"
CDN_BASE = f"https://aladin.wxqcloud.qq.com/aladin/ffmepeg/video-decode/{CDN_VERSION}"
WASM_ASSETS: dict[str, str] = {
    "wasm_video_decode.js": "78faf7621959e30ba05c0acf7182dd14bcbd7dfe45529476649f39b20e5dbea3",
    "wasm_video_decode.wasm": "dca796bacec37d8522c7983b3945e5d579bd74164e3b21f0ebc773be6dfc8b6e",
}
WASM_ASSET_SIZES: dict[str, int] = {
    "wasm_video_decode.js": 174692,
    "wasm_video_decode.wasm": 3785516,
}

FAKE_HOST = "http://wechat-decrypt.local"
FAKE_HOSTNAME = "wechat-decrypt.local"
WORKER_HTML_RELPATH = Path("static") / "wechat-decrypt" / "worker.html"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".wasm": "application/wasm",
}

# Budget: outer 90s must exceed load (20s) + ready (35s) + JS generate (20s).
GENERATE_TIMEOUT_SECONDS = 90.0
PAGE_LOAD_TIMEOUT_MS = 20_000
WASM_READY_TIMEOUT_MS = 35_000
ASSET_DOWNLOAD_TIMEOUT_SECONDS = 60.0
MIN_RETRY_BUDGET_SECONDS = 15.0


# ---------------------------------------------------------------------------
# Mode selection
# ---------------------------------------------------------------------------


def get_keystream_mode() -> str:
    raw = (os.getenv("WECHAT_CHANNELS_KEYSTREAM_MODE") or "").strip().lower() or "auto"
    if raw not in VALID_KEYSTREAM_MODES:
        raise KeystreamUnavailableError(
            f"未知密钥流模式 WECHAT_CHANNELS_KEYSTREAM_MODE={raw!r}，合法取值：{', '.join(VALID_KEYSTREAM_MODES)}"
        )
    return raw


def get_effective_keystream_mode() -> str:
    mode = get_keystream_mode()
    if mode == "auto":
        return "sidecar" if get_keystream_api_base() else "local_wasm"
    return mode


# ---------------------------------------------------------------------------
# WASM asset resolution and download (scheme B)
# ---------------------------------------------------------------------------


def get_worker_html_path() -> Path:
    return Config.ROOT_DIR / WORKER_HTML_RELPATH


def get_wasm_cache_dir() -> Path:
    return Config.DATA_DIR / "wechat-decrypt"


def get_wasm_static_dir() -> Path:
    return Config.ROOT_DIR / "static" / "wechat-decrypt"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=16)
def _cached_sha256(path_str: str, size: int, mtime_ns: int) -> str:
    return _file_sha256(Path(path_str))


def _asset_sha256(path: Path) -> str | None:
    try:
        if not path.is_file():
            return None
        st = path.stat()
    except OSError:
        return None
    try:
        return _cached_sha256(str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return None


def _assets_valid(directory: Path) -> bool:
    try:
        if not directory.is_dir():
            return False
    except OSError:
        return False
    return all(_asset_sha256(directory / name) == expected for name, expected in WASM_ASSETS.items())


_download_lock = threading.Lock()


def _download_one_asset(name: str, expected: str, destination: Path, headers: dict[str, str]) -> Path:
    target = destination / name
    if _asset_sha256(target) == expected:
        return target
    url = f"{CDN_BASE}/{name}"
    expected_size = WASM_ASSET_SIZES.get(name)
    try:
        with requests.get(
            url,
            timeout=ASSET_DOWNLOAD_TIMEOUT_SECONDS,
            headers=headers,
            stream=True,
        ) as resp:
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for chunk in resp.iter_content(chunk_size=256 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if expected_size is not None and total > expected_size:
                    raise KeystreamUnavailableError(
                        f"WASM 资产 {name} 体积异常（超过期望 {expected_size} 字节），已拒绝使用"
                    )
                chunks.append(chunk)
    except KeystreamUnavailableError:
        raise
    except requests.RequestException as exc:
        raise KeystreamUnavailableError(
            f"无法从微信官方 CDN 下载 WASM 资产 {name}：{type(exc).__name__}"
        ) from exc
    data = b"".join(chunks)
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected or (expected_size is not None and len(data) != expected_size):
        raise KeystreamUnavailableError(f"WASM 资产 {name} 校验失败（sha256 不匹配），已拒绝使用")

    tmp_path = destination / f"{name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target)
    except OSError as exc:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        if _asset_sha256(target) != expected:
            raise KeystreamUnavailableError(
                f"WASM 资产 {name} 写入缓存目录失败：{type(exc).__name__}"
            ) from exc
    return target


def _download_wasm_assets(destination: Path) -> Path:
    with _download_lock:
        if _assets_valid(destination):
            return destination
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise KeystreamUnavailableError(
                f"无法创建 WASM 资产缓存目录：{type(exc).__name__}"
            ) from exc
        headers = {"User-Agent": getattr(Config, "USER_AGENT", "Mozilla/5.0")}
        for name, expected in WASM_ASSETS.items():
            _download_one_asset(name, expected, destination, headers)
        return destination


def ensure_wasm_assets() -> Path:
    """Return a directory holding sha256-verified WASM assets, downloading if needed."""
    override = (os.getenv("WECHAT_CHANNELS_WASM_DIR") or "").strip()
    if override:
        directory = Path(override)
        if _assets_valid(directory):
            return directory
        raise KeystreamUnavailableError(
            f"WECHAT_CHANNELS_WASM_DIR 指向的目录缺少有效 WASM 资产或 sha256 不匹配：{directory}"
        )
    for directory in (get_wasm_cache_dir(), get_wasm_static_dir()):
        if _assets_valid(directory):
            return directory
    return _download_wasm_assets(get_wasm_cache_dir())


# ---------------------------------------------------------------------------
# sidecar provider
# ---------------------------------------------------------------------------


def _parse_keystream_payload(payload: object) -> bytes | None:
    if payload is None:
        return None
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return None
        compact = re.sub(r"\s+", "", text)
        if re.fullmatch(r"[0-9a-fA-F]+", compact) and len(compact) % 2 == 0:
            try:
                return bytes.fromhex(compact)
            except ValueError:
                pass
        try:
            return base64.b64decode(compact, validate=True)
        except Exception:
            return None
    if isinstance(payload, dict):
        for key in ("keystream", "keystream_hex", "keystream_base64", "data", "hex", "base64"):
            if key in payload:
                parsed = _parse_keystream_payload(payload[key])
                if parsed:
                    return parsed
    if isinstance(payload, list):
        try:
            return bytes(int(x) & 0xFF for x in payload)
        except (TypeError, ValueError):
            return None
    return None


def _safe_sidecar_label(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = parts.hostname or "sidecar"
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme or 'http'}://{host}{port}/api/keystream"
    except Exception:
        return "sidecar/api/keystream"


def fetch_keystream_from_sidecar(decode_key: str, *, timeout: float = 30.0) -> bytes:
    base = get_keystream_api_base()
    if not base:
        raise KeystreamUnavailableError(
            "未配置 WECHAT_CHANNELS_KEYSTREAM_API_URL，无法生成解密密钥流。"
            "请部署 evil0ctal/wechat-decrypt-api 并设置该环境变量，或改用 local_wasm 模式。"
        )

    url = f"{base}/api/keystream"
    last_error = ""
    with requests.Session() as session:
        for body in (
            {"decode_key": decode_key},
            {"decodeKey": decode_key},
        ):
            try:
                resp = session.post(url, json=body, timeout=timeout)
            except requests.RequestException as exc:
                # Do not embed request details: exception text may echo the URL or body.
                last_error = type(exc).__name__
                continue
            if resp.status_code >= 400:
                # Never include the response body: a sidecar may echo decode_key.
                last_error = f"HTTP {resp.status_code}"
                continue
            try:
                data = resp.json()
            except ValueError:
                data = resp.text
            parsed = _parse_keystream_payload(data)
            if not parsed:
                parsed = _parse_keystream_payload(resp.content)
            if parsed:
                # Length is validated strictly by get_keystream; never truncate or pad here.
                return parsed

    raise KeystreamUnavailableError(f"密钥流服务调用失败：{last_error or _safe_sidecar_label(url)}")


# ---------------------------------------------------------------------------
# local_wasm provider (Playwright sync API inside one dedicated worker thread)
# ---------------------------------------------------------------------------


class _WasmSession:
    """Playwright state for one executor generation.

    Every attribute is owned and mutated only by the worker thread of its
    generation. After a timeout the runner drops the whole generation instead of
    touching its objects from another thread.
    """

    def __init__(self) -> None:
        self._playwright: Any = None
        self._browser: Any = None
        self._page: Any = None

    def generate(self, decode_key: str, deadline: float) -> bytes:
        last_error: Exception | None = None
        for attempt in range(2):
            if attempt == 1 and deadline - time.monotonic() < MIN_RETRY_BUDGET_SECONDS:
                break
            try:
                page = self._ensure_page()
                result = page.evaluate("(k) => window.generateKeystream(k)", decode_key)
                return self._decode_result(result)
            except KeystreamUnavailableError as exc:
                last_error = exc
                self.close()
                if attempt == 1 or deadline - time.monotonic() < MIN_RETRY_BUDGET_SECONDS:
                    raise
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Local WASM keystream attempt {} failed: {}",
                    attempt + 1,
                    type(exc).__name__,
                )
                self.close()
                if attempt == 1 or deadline - time.monotonic() < MIN_RETRY_BUDGET_SECONDS:
                    raise KeystreamUnavailableError(f"本地 WASM 密钥流生成失败：{exc}") from exc
        raise KeystreamUnavailableError(f"本地 WASM 密钥流生成失败：{last_error}")

    def _decode_result(self, result: object) -> bytes:
        if not isinstance(result, dict):
            raise KeystreamUnavailableError("本地 WASM worker 返回格式异常")
        payload = result.get("base64")
        try:
            stream = base64.b64decode(str(payload or ""), validate=True)
        except Exception as exc:
            raise KeystreamUnavailableError("本地 WASM 密钥流 base64 解码失败") from exc
        reported_size = result.get("size")
        if reported_size != KEYSTREAM_SIZE or len(stream) != KEYSTREAM_SIZE:
            raise KeystreamUnavailableError(
                f"本地 WASM 密钥流长度异常（期望 {KEYSTREAM_SIZE}，实际 {len(stream)}）"
            )
        return stream

    def _start_browser(self) -> None:
        try:
            from src.utils.playwright_driver import install_playwright_windows_path_fix
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            raise KeystreamUnavailableError(
                "本地解密组件不可用：未安装 Playwright（可配置 WECHAT_CHANNELS_KEYSTREAM_API_URL 使用 sidecar）"
            ) from exc

        install_playwright_windows_path_fix()
        if self._playwright is None:
            self._playwright = sync_playwright().start()
        try:
            self._browser = self._playwright.chromium.launch(headless=True)
        except Exception as exc:
            raise KeystreamUnavailableError(f"本地 Chromium 启动失败：{exc}") from exc

    def _ensure_page(self) -> Any:
        if self._page is not None and not self._page.is_closed():
            return self._page
        asset_dir = ensure_wasm_assets()
        worker_path = get_worker_html_path()
        if not worker_path.is_file():
            raise KeystreamUnavailableError(f"缺少 WASM worker 页面文件：{worker_path}")
        try:
            routes = {
                "/worker.html": (worker_path.read_bytes(), CONTENT_TYPES[".html"]),
                "/wasm_video_decode.js": (
                    (asset_dir / "wasm_video_decode.js").read_bytes(),
                    CONTENT_TYPES[".js"],
                ),
                "/wasm_video_decode.wasm": (
                    (asset_dir / "wasm_video_decode.wasm").read_bytes(),
                    CONTENT_TYPES[".wasm"],
                ),
            }
        except OSError as exc:
            raise KeystreamUnavailableError(f"读取 WASM 资产失败：{type(exc).__name__}") from exc
        if self._browser is None or not self._browser.is_connected():
            self._start_browser()

        def handler(route: Any) -> None:
            try:
                parts = urlsplit(route.request.url)
            except Exception:
                route.abort()
                return
            if (
                parts.scheme != "http"
                or (parts.hostname or "").lower() != FAKE_HOSTNAME
                or parts.port not in (None, 80)
            ):
                route.abort()
                return
            entry = routes.get(parts.path)
            if entry is None:
                route.abort()
                return
            body, content_type = entry
            route.fulfill(status=200, body=body, headers={"Content-Type": content_type})

        page = self._browser.new_page()
        try:
            # Catch-all route: every non-local request is aborted (no network egress).
            page.route("**/*", handler)
            page.goto(f"{FAKE_HOST}/worker.html", wait_until="domcontentloaded", timeout=PAGE_LOAD_TIMEOUT_MS)
            page.wait_for_function(
                "typeof Module !== 'undefined' && typeof Module.WxIsaac64 !== 'undefined'",
                timeout=WASM_READY_TIMEOUT_MS,
            )
        except Exception as exc:
            try:
                page.close()
            except Exception:
                pass
            raise KeystreamUnavailableError(f"本地 WASM 页面加载失败：{exc}") from exc
        self._page = page
        return page

    def close(self) -> None:
        page, self._page = self._page, None
        browser, self._browser = self._browser, None
        playwright, self._playwright = self._playwright, None
        if page is not None:
            try:
                page.close()
            except Exception:
                pass
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        if playwright is not None:
            try:
                playwright.stop()
            except Exception:
                pass


class _WasmKeystreamRunner:
    """Owns executor generations; every Playwright call runs in one dedicated thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._executor: ThreadPoolExecutor | None = None
        self._session: _WasmSession | None = None
        self._abandoned: list[tuple[ThreadPoolExecutor, _WasmSession | None]] = []

    def generate(self, decode_key: str, *, timeout: float = GENERATE_TIMEOUT_SECONDS) -> bytes:
        # Resolve/download assets before spinning up Chromium so config/network
        # errors fail fast with an actionable message.
        ensure_wasm_assets()
        deadline = time.monotonic() + timeout
        if not self._lock.acquire(timeout=timeout):
            raise KeystreamUnavailableError("本地 WASM 密钥流服务繁忙，等待超时")
        try:
            executor, session = self._ensure_generation()
            remaining = max(0.1, deadline - time.monotonic())
            try:
                future = executor.submit(session.generate, decode_key, deadline)
                return future.result(timeout=remaining)
            except FutureTimeoutError as exc:
                self._abandon_generation()
                raise KeystreamUnavailableError(
                    f"本地 WASM 密钥流生成超时（超过 {int(timeout)} 秒），请稍后重试"
                ) from exc
            except KeystreamUnavailableError:
                raise
            except Exception as exc:
                raise KeystreamUnavailableError(f"本地 WASM 密钥流生成失败：{exc}") from exc
        finally:
            self._lock.release()

    def _ensure_generation(self) -> tuple[ThreadPoolExecutor, _WasmSession]:
        if self._executor is None or self._session is None:
            self._session = _WasmSession()
            self._executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="wechat-wasm-keystream"
            )
        return self._executor, self._session

    def _abandon_generation(self) -> None:
        if self._executor is None:
            return
        abandoned = (self._executor, self._session)
        self._executor = None
        self._session = None
        self._abandoned.append(abandoned)
        self._abandoned = self._abandoned[-4:]
        try:
            # Let the blocking JS-level timeout unwind the old worker thread.
            abandoned[0].shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    @staticmethod
    def _shutdown_generation(
        executor: ThreadPoolExecutor, session: _WasmSession | None, *, timeout: float
    ) -> None:
        closed = session is None
        if session is not None:
            try:
                executor.submit(session.close).result(timeout=timeout)
                closed = True
            except Exception:
                closed = False
        try:
            executor.shutdown(wait=closed, cancel_futures=True)
        except Exception:
            pass

    def shutdown(self, *, timeout: float = 15.0) -> None:
        if not self._lock.acquire(timeout=timeout):
            return
        try:
            generations: list[tuple[ThreadPoolExecutor, _WasmSession | None]] = []
            if self._executor is not None:
                generations.append((self._executor, self._session))
            self._executor = None
            self._session = None
            generations.extend(self._abandoned)
            self._abandoned = []
        finally:
            self._lock.release()
        for executor, session in generations:
            self._shutdown_generation(executor, session, timeout=timeout)


_runner: _WasmKeystreamRunner | None = None
_runner_lock = threading.Lock()


def _get_runner() -> _WasmKeystreamRunner:
    global _runner
    with _runner_lock:
        if _runner is None:
            _runner = _WasmKeystreamRunner()
        return _runner


def shutdown_runner() -> None:
    """Tear down the module-level WASM runner (tests / process shutdown)."""
    global _runner
    with _runner_lock:
        runner, _runner = _runner, None
    if runner is not None:
        runner.shutdown()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _validate_keystream(stream: object, mode: str) -> bytes:
    if not isinstance(stream, (bytes, bytearray)):
        raise KeystreamUnavailableError(f"密钥流类型异常（模式={mode}）")
    data = bytes(stream)
    if len(data) != KEYSTREAM_SIZE:
        raise KeystreamUnavailableError(
            f"密钥流长度异常（模式={mode}，期望 {KEYSTREAM_SIZE}，实际 {len(data)}）"
        )
    return data


def get_keystream(decode_key: str) -> bytes:
    """Generate the 128KB reversed Isaac64 keystream according to the configured mode."""
    key = str(decode_key or "").strip()
    if not key:
        raise KeystreamUnavailableError("decode_key 为空，无法生成密钥流")
    mode = get_effective_keystream_mode()
    if mode == "sidecar":
        stream: object = fetch_keystream_from_sidecar(key)
    elif mode == "local_wasm":
        stream = _get_runner().generate(key)
    elif mode == "python":
        logger.warning(
            "WECHAT_CHANNELS_KEYSTREAM_MODE=python is experimental and incompatible with official WeChat files"
        )
        from services.wechat_channels_download.isaac64 import Isaac64

        stream = Isaac64(key).generate_keystream(KEYSTREAM_SIZE, word_format="be_swap32")
    else:  # pragma: no cover - guarded by get_effective_keystream_mode
        raise KeystreamUnavailableError(f"未知密钥流模式：{mode}")
    return _validate_keystream(stream, mode)


def _playwright_importable() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("playwright") is not None
    except Exception:
        return False


def get_keystream_status() -> dict[str, Any]:
    """Non-invasive status for diagnostics (never starts a browser or downloads assets)."""
    raw_mode = (os.getenv("WECHAT_CHANNELS_KEYSTREAM_MODE") or "").strip().lower() or "auto"
    mode_valid = raw_mode in VALID_KEYSTREAM_MODES
    sidecar_configured = bool(get_keystream_api_base())
    if not mode_valid:
        effective_mode = "invalid"
    elif raw_mode == "auto":
        effective_mode = "sidecar" if sidecar_configured else "local_wasm"
    else:
        effective_mode = raw_mode

    asset_dir: Path | None = None
    override = (os.getenv("WECHAT_CHANNELS_WASM_DIR") or "").strip()
    if override:
        # Mirror ensure_wasm_assets(): an explicit override never falls back to
        # the cache/static directories.
        override_dir = Path(override)
        default_asset_dir = override_dir
        if _assets_valid(override_dir):
            asset_dir = override_dir
    else:
        default_asset_dir = get_wasm_cache_dir()
        for candidate in (default_asset_dir, get_wasm_static_dir()):
            if _assets_valid(candidate):
                asset_dir = candidate
                break
    worker_path = get_worker_html_path()
    return {
        "mode": raw_mode,
        "effective_mode": effective_mode,
        "mode_valid": mode_valid,
        "wasm_assets_ready": bool(asset_dir and worker_path.is_file()),
        "wasm_asset_dir": str(asset_dir or default_asset_dir),
        "worker_html_ready": worker_path.is_file(),
        "playwright_importable": _playwright_importable(),
        "sidecar_configured": sidecar_configured,
    }
