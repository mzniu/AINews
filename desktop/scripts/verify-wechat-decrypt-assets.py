"""Verify the staged desktop app ships the WeChat Channels worker page only.

The official WASM binaries are intentionally NOT bundled (scheme B): they are
downloaded from the WeChat CDN on first use into DATA_DIR/wechat-decrypt and
verified against pinned sha256 hashes at runtime. This script fails the build if
the worker page is missing/malformed or if WASM binaries were accidentally staged.

Usage:
  python desktop/scripts/verify-wechat-decrypt-assets.py --app-dir <bundle>/app
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ASSET_REL_DIR = Path("static") / "wechat-decrypt"
WORKER_NAME = "worker.html"
FORBIDDEN_BINARY_NAMES = ("wasm_video_decode.wasm", "wasm_video_decode.js")
REQUIRED_WORKER_MARKERS = ("WxIsaac64", "generateKeystream", 'src="wasm_video_decode.js"')


def verify(app_dir: Path) -> list[str]:
    errors: list[str] = []
    asset_dir = app_dir / ASSET_REL_DIR
    worker = asset_dir / WORKER_NAME
    if not worker.is_file():
        errors.append(f"missing WeChat decrypt worker page: {worker}")
    else:
        try:
            text = worker.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            errors.append(f"unreadable worker page {worker}: {exc}")
        else:
            for marker in REQUIRED_WORKER_MARKERS:
                if marker not in text:
                    errors.append(f"worker page missing marker {marker!r}: {worker}")

    reported: set[Path] = set()
    if asset_dir.is_dir():
        for path in sorted(asset_dir.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() == ".wasm" or path.name in FORBIDDEN_BINARY_NAMES:
                reported.add(path)
                errors.append(
                    f"WASM asset must not be bundled (scheme B, fetched at first use): {path}"
                )
    # Catch the official binaries staged anywhere else under the app tree too.
    for path in sorted(app_dir.rglob("wasm_video_decode.*")):
        if path.is_file() and path not in reported:
            errors.append(
                f"WASM asset must not be bundled (scheme B, fetched at first use): {path}"
            )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", type=Path, required=True)
    args = parser.parse_args()
    app_dir = args.app_dir.resolve()
    if not app_dir.is_dir():
        print(f"FAIL: app dir does not exist: {app_dir}", file=sys.stderr)
        return 1
    errors = verify(app_dir)
    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(f"OK: WeChat decrypt worker page staged and no WASM binaries bundled ({app_dir})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
