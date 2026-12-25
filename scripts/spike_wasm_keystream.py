"""M0 spike: generate WeChat Channels keystream via official WASM in headless Chromium.

Validates (see docs/superpowers/specs/2026-12-25-wechat-channels-local-wasm-keystream-spec.md):
  * official CDN assets are downloadable and match pinned sha256
  * `page.route()` local fulfill works for the emscripten loader + .wasm streaming
  * `Module.WxIsaac64` call contract: `new Module.WxIsaac64(key)` -> `await generate(131072)`
    -> `window.wasm_isaac_generate(ptr, size)` callback, reversed keystream -> XOR prefix
  * Playwright sync API runs inside one dedicated worker thread (the planned executor shape)

Usage:
  venv/Scripts/python.exe scripts/spike_wasm_keystream.py \
      --sample "D:/git/WeChat-Channels-Video-File-Decryption/wx_encrypted.mp4" \
      --decode-key 2136343393
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

KEYSTREAM_SIZE = 131072
CDN_VERSION = "1.2.46"
CDN_BASE = f"https://aladin.wxqcloud.qq.com/aladin/ffmepeg/video-decode/{CDN_VERSION}"
ASSETS = {
    "wasm_video_decode.wasm": "dca796bacec37d8522c7983b3945e5d579bd74164e3b21f0ebc773be6dfc8b6e",
    "wasm_video_decode.js": "78faf7621959e30ba05c0acf7182dd14bcbd7dfe45529476649f39b20e5dbea3",
}
FAKE_HOST = "http://wechat-decrypt.local"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".wasm": "application/wasm",
}

WORKER_HTML = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>wasm keystream spike</title></head>
<body>
<script>
window.VTS_WASM_URL = '{FAKE_HOST}/wasm_video_decode.wasm';
window.VTS_WASM_CDN_URL = window.VTS_WASM_URL;
window.MAX_HEAP_SIZE = 33554432;
window.__keystreamReversed = null;
window.wasm_isaac_generate = function(ptr, size) {{
  const wasmArray = new Uint8Array(Module.HEAPU8.buffer, ptr, size);
  window.__keystreamReversed = wasmArray.slice().reverse();
}};
window.generateKeystream = async function(decodeKey) {{
  if (typeof Module === 'undefined' || !Module.WxIsaac64) {{
    throw new Error('WASM module not ready');
  }}
  window.__keystreamReversed = null;
  const decryptor = await new Module.WxIsaac64(String(decodeKey));
  await decryptor.generate({KEYSTREAM_SIZE});
  try {{ await decryptor.delete(); }} catch (e) {{}}
  const ks = window.__keystreamReversed;
  window.__keystreamReversed = null;
  if (!ks || ks.length === 0) throw new Error('empty keystream');
  let s = '';
  const CHUNK = 0x8000;
  for (let i = 0; i < ks.length; i += CHUNK) {{
    s += String.fromCharCode.apply(null, ks.subarray(i, i + CHUNK));
  }}
  return {{ size: ks.length, base64: btoa(s) }};
}};
</script>
<script src="{FAKE_HOST}/wasm_video_decode.js"></script>
</body>
</html>
"""


def fetch_assets(cache_dir: Path, verify: bool = True) -> dict[str, Path]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for name, expected in ASSETS.items():
        dest = cache_dir / name
        data = None
        if dest.exists():
            data = dest.read_bytes()
            if not verify or hashlib.sha256(data).hexdigest() == expected:
                out[name] = dest
                continue
        url = f"{CDN_BASE}/{name}"
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        data = resp.content  # requests auto-decompresses gzip Content-Encoding
        actual = hashlib.sha256(data).hexdigest()
        if verify and actual != expected:
            raise SystemExit(f"sha256 mismatch for {name}: {actual} != {expected}")
        dest.write_bytes(data)
        out[name] = dest
    return out


def run_spike(
    assets: dict[str, Path],
    sample: Path,
    decode_key: str,
    save_decrypted: str = "",
) -> dict:
    """Run all Playwright calls inside one dedicated thread (planned executor shape)."""
    from src.utils.playwright_driver import install_playwright_windows_path_fix
    from playwright.sync_api import sync_playwright

    files = {name: path.read_bytes() for name, path in assets.items()}
    routes: dict[str, tuple[bytes, str]] = {
        "/wasm_video_decode.js": (files["wasm_video_decode.js"], CONTENT_TYPES[".js"]),
        "/wasm_video_decode.wasm": (files["wasm_video_decode.wasm"], CONTENT_TYPES[".wasm"]),
        "/worker.html": (WORKER_HTML.encode("utf-8"), CONTENT_TYPES[".html"]),
    }
    thread_ids: list[int] = []

    def _session() -> dict:
        install_playwright_windows_path_fix()
        thread_ids.append(threading.get_ident())
        started = time.perf_counter()
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()

            def handler(route):
                url = route.request.url
                path = url[len(FAKE_HOST):] if url.startswith(FAKE_HOST) else url
                path = path.split("?", 1)[0]
                entry = routes.get(path)
                if entry is None:
                    route.abort()
                    return
                body, ctype = entry
                route.fulfill(status=200, body=body, headers={"Content-Type": ctype})

            page.route(f"{FAKE_HOST}/**", handler)
            page.on("console", lambda msg: print(f"[browser:{msg.type}] {msg.text}"))
            page.on("pageerror", lambda err: print(f"[pageerror] {err}"))

            t0 = time.perf_counter()
            page.goto(f"{FAKE_HOST}/worker.html", wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_function(
                "typeof Module !== 'undefined' && typeof Module.WxIsaac64 !== 'undefined'",
                timeout=60_000,
            )
            ready_sec = time.perf_counter() - t0

            t1 = time.perf_counter()
            result = page.evaluate("(k) => window.generateKeystream(k)", decode_key)
            gen_sec = time.perf_counter() - t1

            browser.close()
        return {
            "thread_id": thread_ids[0],
            "ready_sec": round(ready_sec, 3),
            "generate_sec": round(gen_sec, 3),
            "total_sec": round(time.perf_counter() - started, 3),
            "result": result,
        }

    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wechat-wasm-keystream")
    try:
        session = executor.submit(_session).result(timeout=120)
    finally:
        executor.shutdown(wait=True)

    keystream = base64.b64decode(session["result"]["base64"])
    report = {
        "decode_key_sha256": hashlib.sha256(decode_key.encode("utf-8")).hexdigest(),
        "keystream_size": len(keystream),
        "keystream_sha256": hashlib.sha256(keystream).hexdigest(),
        "keystream_raw_sha256": hashlib.sha256(keystream[::-1]).hexdigest(),
        "keystream_head16": keystream[:16].hex(),
        "thread_id": session["thread_id"],
        "caller_thread_id": threading.get_ident(),
        "ready_sec": session["ready_sec"],
        "generate_sec": session["generate_sec"],
        "total_sec": session["total_sec"],
        "asset_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in assets.items()},
    }
    if len(keystream) != KEYSTREAM_SIZE:
        report["error"] = f"keystream length {len(keystream)} != {KEYSTREAM_SIZE}"
        return report

    if sample.exists():
        raw = sample.read_bytes()
        prefix = raw[:KEYSTREAM_SIZE]
        decrypted_prefix = bytes(a ^ b for a, b in zip(prefix, keystream))
        report["decrypted_head32_hex"] = decrypted_prefix[:32].hex()
        report["ftyp_offset"] = decrypted_prefix[:32].find(b"ftyp")
        report["mp4_valid"] = decrypted_prefix[4:8] == b"ftyp"
        # Full-file check: only the first 128KB is XOR-encrypted, the tail must pass through untouched.
        full_decrypted = decrypted_prefix + raw[KEYSTREAM_SIZE:]
        report["sample_size"] = len(raw)
        report["sample_tail_untouched"] = full_decrypted[KEYSTREAM_SIZE:] == raw[KEYSTREAM_SIZE:]
        report["full_decrypted_sha256"] = hashlib.sha256(full_decrypted).hexdigest()
        if save_decrypted:
            sample.parent.mkdir(parents=True, exist_ok=True)
            Path(save_decrypted).write_bytes(full_decrypted)
            report["decrypted_saved_to"] = str(save_decrypted)
    else:
        report["sample_error"] = f"sample not found: {sample}"
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-dir", default="data/wechat-decrypt-spike")
    parser.add_argument(
        "--sample",
        default="D:/git/WeChat-Channels-Video-File-Decryption/wx_encrypted.mp4",
    )
    parser.add_argument("--decode-key", default="2136343393")
    parser.add_argument("--no-verify", action="store_true")
    parser.add_argument("--json-out", default="")
    parser.add_argument("--save-decrypted", default="")
    args = parser.parse_args()

    assets = fetch_assets(Path(args.cache_dir), verify=not args.no_verify)
    print("assets:", json.dumps({k: str(v) for k, v in assets.items()}, ensure_ascii=False))
    report = run_spike(assets, Path(args.sample), args.decode_key, save_decrypted=args.save_decrypted)
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.json_out:
        Path(args.json_out).write_text(text, encoding="utf-8")
    return 0 if report.get("mp4_valid") else 1


if __name__ == "__main__":
    sys.exit(main())
