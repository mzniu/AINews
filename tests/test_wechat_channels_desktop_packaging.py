"""Desktop bundle checks for the WeChat Channels worker page and first-run WASM.

The WASM binaries are not bundled (scheme B): the desktop app must ship
static/wechat-decrypt/worker.html and download the official WASM assets into
DATA_DIR/wechat-decrypt on first use.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "static" / "wechat-decrypt" / "worker.html"
STAGE_SCRIPT = ROOT / "desktop" / "scripts" / "stage-app-bundle-copy.ps1"
VERIFY_SCRIPT = ROOT / "desktop" / "scripts" / "verify-wechat-decrypt-assets.py"


def _powershell() -> str | None:
    if sys.platform != "win32":
        return None
    return shutil.which("powershell") or shutil.which("pwsh")


def _run_verify(app_dir: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT), "--app-dir", str(app_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def test_verify_accepts_staged_worker_page_only(tmp_path):
    app_dir = tmp_path / "app"
    asset_dir = app_dir / "static" / "wechat-decrypt"
    asset_dir.mkdir(parents=True)
    shutil.copy2(WORKER, asset_dir / "worker.html")

    result = _run_verify(app_dir)

    assert result.returncode == 0, result.stderr
    assert "OK:" in result.stdout


def test_verify_rejects_missing_worker_or_bundled_wasm(tmp_path):
    app_dir = tmp_path / "app"
    asset_dir = app_dir / "static" / "wechat-decrypt"
    asset_dir.mkdir(parents=True)
    missing = _run_verify(app_dir)
    assert missing.returncode == 1
    assert "missing WeChat decrypt worker page" in missing.stderr

    shutil.copy2(WORKER, asset_dir / "worker.html")
    for name in ("wasm_video_decode.wasm", "wasm_video_decode.js"):
        bundled_file = asset_dir / name
        bundled_file.write_bytes(b"binary")
        bundled = _run_verify(app_dir)
        assert bundled.returncode == 1
        assert "must not be bundled" in bundled.stderr
        assert bundled.stderr.count(name) == 1
        bundled_file.unlink()

    (asset_dir / "worker.html").write_text("<!-- WxIsaac64 only -->", encoding="utf-8")
    broken = _run_verify(app_dir)
    assert broken.returncode == 1
    assert "generateKeystream" in broken.stderr


def test_stage_script_copies_worker_page_into_app_bundle(tmp_path):
    powershell = _powershell()
    if not powershell:
        pytest.skip("PowerShell staging script only runs on Windows")
    repo = tmp_path / "repo"
    (repo / "static" / "wechat-decrypt").mkdir(parents=True)
    shutil.copy2(WORKER, repo / "static" / "wechat-decrypt" / "worker.html")
    (repo / "web_server.py").write_text("# entry\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_excluded.py").write_text("x = 1\n", encoding="utf-8")
    app_dst = tmp_path / "app"
    app_dst.mkdir()

    completed = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(STAGE_SCRIPT),
            "-RepoRoot",
            str(repo),
            "-AppDst",
            str(app_dst),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert (app_dst / "static" / "wechat-decrypt" / "worker.html").is_file()
    assert not (app_dst / "tests").exists()
    assert _run_verify(app_dst).returncode == 0


def test_packaged_layout_resolves_worker_and_downloads_wasm_to_data_dir(tmp_path):
    app_dir = tmp_path / "bundle-resources" / "app"
    asset_dir = app_dir / "static" / "wechat-decrypt"
    asset_dir.mkdir(parents=True)
    shutil.copy2(WORKER, asset_dir / "worker.html")
    data_dir = tmp_path / "appdata"

    script = r"""
import hashlib
import json
from pathlib import Path
from services.wechat_channels_download import keystream

class FakeResponse:
    status_code = 200
    headers = {}
    def __init__(self, data): self._data = data
    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def raise_for_status(self): return None
    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._data), chunk_size):
            yield self._data[i:i + chunk_size]

js_bytes = b"/* fake wasm loader */"
wasm_bytes = b"\x00asm\x01\x00\x00\x00"
payloads = {
    "wasm_video_decode.js": js_bytes,
    "wasm_video_decode.wasm": wasm_bytes,
}
requested = []
def fake_get(url, **kwargs):
    name = url.rsplit("/", 1)[-1]
    requested.append(name)
    return FakeResponse(payloads[name])

keystream.WASM_ASSETS = {
    name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()
}
keystream.WASM_ASSET_SIZES = {name: len(data) for name, data in payloads.items()}
keystream.requests.get = fake_get

before = keystream.get_keystream_status()
asset_dir = keystream.ensure_wasm_assets()
after = keystream.get_keystream_status()
print(json.dumps({
    "worker": str(keystream.get_worker_html_path()),
    "worker_ready": before["worker_html_ready"],
    "cache_dir": str(keystream.get_wasm_cache_dir()),
    "static_dir": str(keystream.get_wasm_static_dir()),
    "assets_ready_before": before["wasm_assets_ready"],
    "asset_dir": str(asset_dir),
    "requested": requested,
    "assets_ready_after": after["wasm_assets_ready"],
    "wasm_asset_dir": after["wasm_asset_dir"],
}))
"""
    env = dict(os.environ)
    env["AINEWS_RESOURCE_DIR"] = str(app_dir.resolve())
    env["AINEWS_DATA_DIR"] = str(data_dir.resolve())
    env["PYTHONPATH"] = str(ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("WECHAT_CHANNELS_WASM_DIR", None)
    env.pop("WECHAT_CHANNELS_KEYSTREAM_MODE", None)
    env.pop("WECHAT_CHANNELS_KEYSTREAM_API_URL", None)
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    expected_asset_dir = asset_dir.resolve()
    expected_cache_dir = (data_dir / "wechat-decrypt").resolve()
    assert payload["worker"] == str(expected_asset_dir / "worker.html")
    assert payload["worker_ready"] is True
    assert payload["static_dir"] == str(expected_asset_dir)
    assert payload["cache_dir"] == str(expected_cache_dir)
    assert payload["assets_ready_before"] is False
    assert payload["asset_dir"] == str(expected_cache_dir)
    assert sorted(payload["requested"]) == ["wasm_video_decode.js", "wasm_video_decode.wasm"]
    assert payload["assets_ready_after"] is True
    assert payload["wasm_asset_dir"] == str(expected_cache_dir)
    assert (data_dir / "wechat-decrypt" / "wasm_video_decode.wasm").read_bytes() == b"\x00asm\x01\x00\x00\x00"
