"""Install bundle must cover runtime requirements (except first-run extras)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _parse_names(text: str) -> set[str]:
    out: set[str] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        head = line.split(";", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", head)
        if m:
            out.add(m.group(1).split("[", 1)[0])
    return out


def test_runtime_requirements_subset_of_desktop_bundle():
    runtime = _parse_names((ROOT / "requirements.txt").read_text(encoding="utf-8"))
    bundle = _parse_names((ROOT / "requirements-desktop-bundle.txt").read_text(encoding="utf-8"))
    extras = _parse_names((ROOT / "requirements-desktop-extras.txt").read_text(encoding="utf-8"))
    # LaMa / opencv download on first run, not in slim bundle.
    allowed_missing = extras | {"simple-lama-inpainting", "opencv-python-headless"}
    missing = sorted(runtime - bundle - allowed_missing)
    assert not missing, f"requirements.txt not in bundle: {missing}"