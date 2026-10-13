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
    leftover = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.py")}
    assert leftover == {"web_server.py"}


def test_verify_bundled_backend_rejects_extra_py(tmp_path: Path) -> None:
    (tmp_path / "web_server.bin").write_bytes(b"MZ")
    (tmp_path / "web_server.py").write_text("pass\n", encoding="utf-8")
    (tmp_path / "extra.py").write_text("x\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        verify_bundled_backend(tmp_path)


def test_strip_keeps_funasr_standalone_scripts(tmp_path: Path) -> None:
    worker = tmp_path / "services" / "funasr_worker.py"
    worker.parent.mkdir()
    worker.write_text("print(1)\n", encoding="utf-8")
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "x.py").write_text("x\n", encoding="utf-8")
    (tmp_path / "web_server.bin").write_bytes(b"MZ")
    strip_bundled_app_sources(tmp_path)
    install_launcher(tmp_path)
    verify_bundled_backend(tmp_path)
    assert worker.is_file()
