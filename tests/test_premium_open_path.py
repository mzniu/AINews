import pytest

from services.premium_video.open_path import (
    OpenPathError,
    launch_conversation_path,
    resolve_conversation_path,
)


@pytest.fixture(autouse=True)
def _clear_path_caches_after_test():
    yield
    from src.utils.paths import get_data_dir, get_resource_dir

    get_data_dir.cache_clear()
    get_resource_dir.cache_clear()


def _roots(monkeypatch, tmp_path):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AINEWS_RESOURCE_DIR", str(tmp_path / "resource"))
    (tmp_path / "data").mkdir()
    (tmp_path / "resource").mkdir()
    from src.utils.paths import get_data_dir, get_resource_dir

    get_data_dir.cache_clear()
    get_resource_dir.cache_clear()


def test_data_file_and_relative_data_path_can_open(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    video = tmp_path / "data" / "premium-videos" / "clip.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"mp4")
    assert resolve_conversation_path("job1", str(video)) == video.resolve()
    assert resolve_conversation_path("job1", "data/premium-videos/clip.mp4") == video.resolve()


def test_path_outside_the_job_is_refused(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("no", encoding="utf-8")
    with pytest.raises(OpenPathError) as raised:
        resolve_conversation_path("job1", str(secret))
    assert raised.value.status == 403


def test_parent_traversal_is_refused(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    with pytest.raises(OpenPathError):
        resolve_conversation_path("job1", "data/premium-videos/../secret.txt")


def test_missing_file_is_not_found(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    missing = tmp_path / "data" / "premium-videos" / "gone.mp4"
    with pytest.raises(OpenPathError) as raised:
        resolve_conversation_path("job1", str(missing))
    assert raised.value.status == 404


def test_this_jobs_temp_workspace_can_open(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "services.premium_video.open_path._temp_roots",
        lambda: [tmp_path / "temp"],
    )
    folder = tmp_path / "temp" / "premium-job1-abcd" / "drafts"
    folder.mkdir(parents=True)
    plan = folder / "plan.json"
    plan.write_text("{}", encoding="utf-8")
    assert resolve_conversation_path("job1", str(plan)) == plan.resolve()
    other = tmp_path / "temp" / "premium-job2-abcd" / "plan.json"
    other.parent.mkdir(parents=True)
    other.write_text("{}", encoding="utf-8")
    with pytest.raises(OpenPathError):
        resolve_conversation_path("job1", str(other))


def test_click_opens_the_file_and_right_click_selects_it(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    video = tmp_path / "data" / "clip.mp4"
    video.write_bytes(b"mp4")
    opened = []
    revealed = []
    monkeypatch.setattr("services.premium_video.open_path.os.startfile", lambda path: opened.append(path))
    monkeypatch.setattr(
        "services.premium_video.open_path.subprocess.Popen",
        lambda args, **kwargs: revealed.append(args),
    )
    launch_conversation_path(video, reveal=False)
    launch_conversation_path(video, reveal=True)
    assert opened == [str(video)]
    assert revealed[0] == ["explorer", f"/select,{video}"]


def test_programs_are_not_launched(tmp_path, monkeypatch):
    _roots(monkeypatch, tmp_path)
    program = tmp_path / "data" / "setup.exe"
    program.write_bytes(b"MZ")
    resolved = resolve_conversation_path("job1", str(program))
    with pytest.raises(OpenPathError):
        launch_conversation_path(resolved, reveal=False)
