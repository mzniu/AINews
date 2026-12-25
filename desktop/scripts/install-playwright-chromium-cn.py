"""Install Playwright Chromium on Windows using npmmirror (CFT paths).

Playwright v1.58+ downloads Chrome-for-Testing via builds/cft/... which breaks when
PLAYWRIGHT_DOWNLOAD_HOST points at legacy npmmirror/playwright mirrors (404).
This script downloads the same zips from cdn.npmmirror.com and lays them out as
`playwright install chromium` would under PLAYWRIGHT_BROWSERS_PATH.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import playwright


def _driver_package() -> Path:
    return Path(playwright.__file__).resolve().parent / "driver" / "package"


def _platform() -> str:
    if sys.platform != "win32":
        raise SystemExit("install-playwright-chromium-cn.py only supports Windows")
    return "win64"


def _browser_row(name: str, data: dict) -> dict:
    for row in data.get("browsers", []):
        if row.get("name") == name:
            return row
    raise KeyError(name)


def _targets(browsers_path: Path, only_chromium: bool) -> list[tuple[str, Path, str]]:
    """Return (log_label, install_dir, download_url)."""
    data = json.loads((_driver_package() / "browsers.json").read_text(encoding="utf-8"))
    plat = _platform()
    out: list[tuple[str, Path, str]] = []

    def add(name: str, folder: str, url: str) -> None:
        row = _browser_row(name, data)
        revision = str(row["revision"])
        out.append((name, browsers_path / f"{folder}-{revision}", url))

    chromium = _browser_row("chromium", data)
    ver = chromium["browserVersion"]
    add(
        "chromium",
        "chromium",
        f"https://cdn.npmmirror.com/binaries/chrome-for-testing/{ver}/{plat}/chrome-{plat}.zip",
    )
    add(
        "chromium-headless-shell",
        "chromium_headless_shell",
        f"https://cdn.npmmirror.com/binaries/chrome-for-testing/{ver}/{plat}/chrome-headless-shell-{plat}.zip",
    )
    if not only_chromium:
        ff = _browser_row("ffmpeg", data)
        rev = str(ff["revision"])
        out.append(
            (
                "ffmpeg",
                browsers_path / f"ffmpeg-{rev}",
                f"https://cdn.npmmirror.com/binaries/playwright/builds/ffmpeg/{rev}/ffmpeg-{plat}.zip",
            )
        )
    return out


def _emit(line: str) -> None:
    print(line, flush=True)


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _emit(f"DOWNLOAD {url}")
    try:
        with urlopen(url, timeout=120) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            read = 0
            chunk = 1024 * 256
            with dest.open("wb") as f:
                while True:
                    block = resp.read(chunk)
                    if not block:
                        break
                    f.write(block)
                    read += len(block)
                    if total > 0:
                        pct = min(99, int(read * 100 / total))
                        _emit(f"PROGRESS {pct}% {read}/{total}")
    except URLError as e:
        raise RuntimeError(f"download failed: {url} ({e})") from e


def _extract(zip_path: Path, install_dir: Path) -> None:
    install_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(install_dir)


def _chromium_ready(browsers_path: Path) -> bool:
    if not browsers_path.is_dir():
        return False
    for entry in browsers_path.iterdir():
        if not entry.is_dir() or not entry.name.lower().startswith("chromium"):
            continue
        for sub in ("chrome-win64", "chrome-win"):
            chrome = entry / sub / "chrome.exe"
            if chrome.is_file():
                return True
    return False


def install(browsers_path: Path, *, skip_existing: bool = True) -> None:
    browsers_path = browsers_path.resolve()
    browsers_path.mkdir(parents=True, exist_ok=True)
    targets = _targets(browsers_path, only_chromium=False)
    for label, install_dir, url in targets:
        if skip_existing and install_dir.is_dir() and any(install_dir.iterdir()):
            _emit(f"SKIP {label} ({install_dir.name})")
            continue
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / "browser.zip"
            _download(url, zip_path)
            if install_dir.exists():
                for child in install_dir.iterdir():
                    if child.is_dir():
                        import shutil

                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink(missing_ok=True)
            _extract(zip_path, install_dir)
            _emit(f"OK {label} -> {install_dir}")
    if not _chromium_ready(browsers_path):
        raise RuntimeError("chromium install finished but chrome.exe not found")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--browsers-path",
        type=Path,
        default=Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")),
        required=not bool(os.environ.get("PLAYWRIGHT_BROWSERS_PATH")),
    )
    args = parser.parse_args()
    if not args.browsers_path:
        print("PLAYWRIGHT_BROWSERS_PATH or --browsers-path required", file=sys.stderr)
        return 2
    try:
        install(args.browsers_path)
    except Exception as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
