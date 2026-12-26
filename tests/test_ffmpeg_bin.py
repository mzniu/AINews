from __future__ import annotations

from pathlib import Path

from src.utils.ffmpeg_bin import find_ffmpeg_exe, resolve_ffmpeg_exe, resolve_ffprobe_exe


def test_prefer_complete_bundled_probe_over_orphaned_path_copy(tmp_path, monkeypatch):
    from src.utils import ffmpeg_bin

    monkeypatch.delenv("AINEWS_FFMPEG_PATH", raising=False)
    monkeypatch.delenv("AINEWS_FFPROBE_PATH", raising=False)
    monkeypatch.setattr(ffmpeg_bin, "get_resource_dir", lambda: tmp_path)
    monkeypatch.setattr(ffmpeg_bin, "_exe_name", lambda name: name + ".exe")
    path = tmp_path / "npm"
    path.mkdir()
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        (path / exe).write_bytes(b"x")
    monkeypatch.setattr(ffmpeg_bin.shutil, "which", lambda name: str(path / (name + ".exe")))
    bundled = tmp_path / "remotion/node_modules/@remotion/compositor-win32-x64-msvc"
    bundled.mkdir(parents=True)
    (bundled / "ffprobe.exe").write_bytes(b"x")
    assert Path(resolve_ffprobe_exe()) == path / "ffprobe.exe"
    (bundled / "avcodec-61.dll").touch()
    assert Path(resolve_ffprobe_exe()) == bundled / "ffprobe.exe"
    monkeypatch.setenv("AINEWS_FFPROBE_PATH", str(path / "ffprobe.exe"))
    assert Path(resolve_ffprobe_exe()) == path / "ffprobe.exe"


def test_resolve_from_ainews_ffmpeg_path_file(tmp_path: Path, monkeypatch):
    ff = tmp_path / "ffmpeg.exe"
    probe = tmp_path / "ffprobe.exe"
    ff.write_bytes(b"x")
    probe.write_bytes(b"y")
    monkeypatch.setenv("AINEWS_FFMPEG_PATH", str(ff))
    monkeypatch.delenv("AINEWS_FFPROBE_PATH", raising=False)
    assert Path(resolve_ffmpeg_exe()).resolve() == ff.resolve()
    assert Path(resolve_ffprobe_exe()).resolve() == probe.resolve()


def test_find_ffmpeg_from_ainews_path_without_path_entry(tmp_path: Path, monkeypatch):
    ff = tmp_path / "ffmpeg.exe"
    ff.write_bytes(b"x")
    monkeypatch.setenv("AINEWS_FFMPEG_PATH", str(ff))
    monkeypatch.setattr("src.utils.ffmpeg_bin.shutil.which", lambda _name: None)

    assert Path(find_ffmpeg_exe()).resolve() == ff.resolve()


def test_resolve_from_resource_parent_ffmpeg_dir(tmp_path: Path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    bundled = tmp_path / "ffmpeg"
    bundled.mkdir()
    ff = bundled / "ffmpeg.exe"
    probe = bundled / "ffprobe.exe"
    ff.write_bytes(b"x")
    probe.write_bytes(b"y")
    monkeypatch.delenv("AINEWS_FFMPEG_PATH", raising=False)
    monkeypatch.delenv("AINEWS_FFPROBE_PATH", raising=False)
    monkeypatch.setenv("AINEWS_RESOURCE_DIR", str(app))
    from src.utils.paths import get_resource_dir

    get_resource_dir.cache_clear()
    try:
        assert Path(resolve_ffmpeg_exe()).resolve() == ff.resolve()
        assert Path(resolve_ffprobe_exe()).resolve() == probe.resolve()
    finally:
        get_resource_dir.cache_clear()
