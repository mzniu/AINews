#!/usr/bin/env python3
"""Verify (and optionally repair) packages in requirements-desktop-bundle.txt."""
from __future__ import annotations

import argparse
import importlib
import os
import platform
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

# Always smoke-import these runtime modules (desktop backend + viral_ref).
_IMPORT_SMOKE: tuple[str, ...] = (
    "numpy",
    "dotenv",
    "loguru",
    "yaml",
    "fastapi",
    "uvicorn",
    "sqlalchemy",
    "psycopg",
    "pgvector",
    "cryptography",
    "PIL",
    "moviepy",
    "requests",
    "bs4",
    "lxml",
    "openai",
    "fastembed",
    "pydantic",
    "apscheduler",
    "playwright",
    "edge_tts",
    "pydub",
    "fontTools",
    "multipart",
    "deepseek_harness",
)

# Installed via pip but may need optional native libs at import (e.g. Cairo on Windows).
_OPTIONAL_SMOKE: tuple[str, ...] = ("cairosvg",)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_requirements() -> Path:
    return _repo_root() / "requirements-desktop-bundle.txt"


def _parse_dist_name(line: str) -> str | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    head = line.split(";", 1)[0].strip()
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", head)
    if not m:
        return None
    name = m.group(1)
    if "[" in head:
        name = head.split("[", 1)[0]
    return name


def _read_requirements(path: Path) -> list[str]:
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        name = _parse_dist_name(line)
        if name:
            names.append(name)
    return names


def _norm_dist(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _dist_installed(dist: str) -> str | None:
    """Return installed version or None."""
    try:
        return version(dist)
    except PackageNotFoundError:
        pass
    key = _norm_dist(dist)
    try:
        from importlib.metadata import distributions

        for d in distributions():
            name = d.metadata.get("Name") or ""
            if _norm_dist(name) == key:
                return d.version
    except Exception:
        pass
    return None


def _import_module(mod: str) -> str | None:
    try:
        importlib.import_module(mod)
        return None
    except Exception as exc:
        return f"{mod}: {exc}"


def verify_requirements(req_path: Path) -> list[str]:
    errors: list[str] = []
    if not req_path.is_file():
        errors.append(f"missing requirements file: {req_path}")
        return errors

    for dist in _read_requirements(req_path):
        if dist.startswith("audioop-lts") and sys.version_info < (3, 13):
            continue
        if _dist_installed(dist) is None:
            errors.append(f"pip package not installed: {dist}")

    for mod in _IMPORT_SMOKE:
        if sys.version_info < (3, 13) and mod == "audioop":
            continue
        err = _import_module(mod)
        if err:
            errors.append(f"smoke import failed: {err}")

    for mod in _OPTIONAL_SMOKE:
        err = _import_module(mod)
        if err:
            print(f"bundled-python-deps: optional import skipped ({mod}): {err.splitlines()[0]}")
        elif mod == "cairosvg" and _dist_installed("cairosvg") is None:
            print("bundled-python-deps: optional cairosvg import ok without pip metadata")

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "check"],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            env={**os.environ, "PYTHONNOUSERSITE": "1"},
        )
        if proc.returncode != 0 and (proc.stdout or proc.stderr):
            lines = (proc.stdout + proc.stderr).strip().splitlines()
            ignore_markers = (
                "torch",
                "simple-lama",
                "pillow<10",
                "setuptools>=",
                "opencv-python",
                "opencv-contrib",
                "segment-anything",
                "typing-extensions",
                "protobuf",
                "onnxruntime",
                "fire ",
                "termcolor",
            )
            serious = [
                ln
                for ln in lines
                if ln.strip() and not any(m in ln.lower() for m in ignore_markers)
            ]
            if serious:
                print(
                    "bundled-python-deps: pip check warnings (non-fatal): "
                    + " | ".join(serious[-5:]),
                    file=sys.stderr,
                )
            else:
                print("bundled-python-deps: pip check noted optional ML extras only (ok)")
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"bundled-python-deps: pip check skipped: {exc}", file=sys.stderr)

    return errors


def _repair_packages(errors: list[str]) -> list[str]:
    """Minimal pip installs from verify errors (avoid full -r reinstall while app may run)."""
    pkgs: list[str] = []
    for err in errors:
        if err.startswith("pip package not installed:"):
            pkgs.append(err.split(":", 1)[1].strip())
    blob = " ".join(errors).lower()
    if "termcolor" in blob and "fire" in blob and "termcolor" not in pkgs:
        pkgs.append("termcolor")
    return pkgs


def repair_requirements(req_path: Path, errors: list[str] | None = None) -> None:
    env = {**os.environ, "PYTHONNOUSERSITE": "1"}
    errors = list(errors or [])
    targeted = _repair_packages(errors)
    if targeted:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--default-timeout",
                "120",
                *targeted,
            ],
            check=True,
            timeout=3600,
            env=env,
        )
        return
    needs_full = any(
        e.startswith("pip package not installed:")
        or e.startswith("smoke import failed:")
        for e in errors
    )
    if not needs_full and errors:
        print(
            "bundled-python-deps: no targeted repair; skipping full requirements install",
            file=sys.stderr,
        )
        return
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--default-timeout",
            "120",
            "--upgrade-strategy",
            "only-if-needed",
            "-r",
            str(req_path),
        ],
        check=True,
        timeout=3600,
        env=env,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--requirements",
        type=Path,
        default=None,
        help="requirements-desktop-bundle.txt (default: repo root)",
    )
    parser.add_argument(
        "--repair",
        action="store_true",
        help="pip install -r requirements when verification fails",
    )
    args = parser.parse_args()
    req = args.requirements or _default_requirements()

    errors = verify_requirements(req)
    if not errors:
        print("bundled-python-deps: ok")
        return 0

    print("bundled-python-deps: FAILED", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)

    if args.repair and req.is_file():
        print("bundled-python-deps: repairing via pip install -r …", file=sys.stderr)
        try:
            repair_requirements(req, errors)
        except subprocess.CalledProcessError as exc:
            print(f"pip install failed: {exc}", file=sys.stderr)
            return 2
        errors = verify_requirements(req)
        if not errors:
            print("bundled-python-deps: ok after repair")
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())