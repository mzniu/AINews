"""Tests for Nuitka release build helper."""
from __future__ import annotations

from pathlib import Path

import pytest

from scripts.nuitka_build_first_party import (
    install_launcher,
    strip_bundled_app_sources,
    verify_bundled_backend,
)


def test_strip_then_launcher_and_verify(tmp_path: Path) -> None:
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "x.py").write_text("x\n", encoding="utf-8")
    (tmp_path / "web_server.bin").write_bytes(b"MZ")
    strip_bundled_app_sources(tmp_path)
    install_launcher(tmp_path)
    verify_bundled_backend(tmp_path)
    assert (tmp_path / "web_server.py").is_file()
    assert not list(tmp_path.rglob("*.py")) or list(tmp_path.rglob("*.py")) == [tmp_path / "web_server.py"]


def test_verify_bundled_backend_rejects_extra_py(tmp_path: Path) -> None:
    (tmp_path / "web_server.bin").write_bytes(b"MZ")
    (tmp_path / "web_server.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "extra.py").write_text("x\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        verify_bundled_backend(tmp_path)
