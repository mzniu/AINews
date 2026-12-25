"""Tests for Nuitka release build helper."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scripts.nuitka_build_first_party import (
    install_interpreter_entry,
    install_launcher,
    strip_bundled_app_sources,
    strip_bundled_dev_artifacts,
    verify_bundled_backend,
    verify_interpreter_backend,
)


@pytest.mark.skipif(os.name != "nt", reason="Desktop staging uses robocopy on Windows")
def test_desktop_staging_leaves_out_remotion_render_media(tmp_path):
    repo = tmp_path / "repo"
    project = repo / "remotion"
    destination = tmp_path / "bundle-resources" / "app"
    destination.mkdir(parents=True)
    keep = ("src/Root.tsx", "public/static/logo.png", "package.json")
    private = ("public/runtime/premium/job/avatar.mp4", "public/runtime/story/voice.mp3", "data/cut.mp4", "out/movie.mp4")
    for name in (*keep, *private):
        asset = project / name
        asset.parent.mkdir(parents=True, exist_ok=True)
        asset.write_bytes(b"fixture")
    script = Path(__file__).resolve().parents[1] / "desktop/scripts/stage-app-bundle-copy.ps1"
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
         "-RepoRoot", str(repo), "-AppDst", str(destination)],
        check=True,
    )
    staged = destination / "remotion"
    assert all((staged / name).is_file() for name in keep)
    assert not any((staged / name).exists() for name in private)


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


def test_interpreter_backend_keeps_first_party_py(tmp_path: Path) -> None:
    entry = tmp_path / "web_server_entry_src.py"
    entry.write_text("def main(): pass\n", encoding="utf-8")
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "x.py").write_text("x\n", encoding="utf-8")
    install_interpreter_entry(tmp_path, entry)
    strip_bundled_dev_artifacts(tmp_path)
    install_launcher(tmp_path)
    verify_interpreter_backend(tmp_path)
    assert (tmp_path / "web_server_entry.py").is_file()
    assert (tmp_path / "api" / "x.py").is_file()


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
