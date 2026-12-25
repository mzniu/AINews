import pytest

from services.publishing.path_guard import PathGuardError, resolve_video_path


def test_resolve_video_path_accepts_data_videos(tmp_path, monkeypatch):
    from src.utils import paths

    data_dir = tmp_path / "data"
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    paths.get_data_dir.cache_clear()
    video_dir = data_dir / "videos"
    video_dir.mkdir(parents=True)
    video = video_dir / "a.mp4"
    video.write_bytes(b"\x00")
    resolved = resolve_video_path("/data/videos/a.mp4")
    assert resolved == video.resolve()


def test_resolve_video_path_accepts_local_uploads(tmp_path, monkeypatch):
    from src.utils import paths

    data_dir = tmp_path / "data"
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    paths.get_data_dir.cache_clear()
    upload = data_dir / "local_uploads" / "20261031" / "clip.mp4"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"\x00")
    resolved = resolve_video_path("/data/local_uploads/20261031/clip.mp4")
    assert resolved == upload.resolve()


def test_resolve_video_path_accepts_premium_cut(tmp_path, monkeypatch):
    from src.utils import paths

    data_dir = tmp_path / "data"
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    paths.get_data_dir.cache_clear()
    video = data_dir / "premium-videos" / "job.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"\x00")
    resolved = resolve_video_path(str(video))
    assert resolved == video.resolve()


def test_resolve_video_path_rejects_escape(tmp_path, monkeypatch):
    from src.utils import paths

    data_dir = tmp_path / "data"
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    paths.get_data_dir.cache_clear()
    (data_dir / "videos").mkdir(parents=True)
    with pytest.raises(PathGuardError):
        resolve_video_path("../../etc/passwd")
