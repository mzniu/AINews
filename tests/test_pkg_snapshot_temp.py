from pathlib import Path
from types import SimpleNamespace

from services.premium_video.pkg_snapshot import choose_pkg_temp_base
from services.premium_video.turns import _workspace


def test_temp_on_another_drive_is_not_the_director_workspace():
    chosen = choose_pkg_temp_base(
        [
            Path("D:/git/AINews/desktop/.nsis-tmp"),
            Path("C:/Users/aindy/AppData/Local"),
        ],
        {"C", "D"},
    )
    assert chosen == Path("C:/Users/aindy/AppData/Local")


def test_missing_snapshot_drive_is_skipped():
    chosen = choose_pkg_temp_base(
        [Path("V:/cache"), Path("C:/Users/aindy/AppData/Local")],
        {"C"},
    )
    assert chosen == Path("C:/Users/aindy/AppData/Local")


def test_workspace_is_created_under_the_pkg_temp_root(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "services.premium_video.turns.pkg_native_temp_root",
        lambda: tmp_path,
    )
    workspace = _workspace(SimpleNamespace(id="job1"))
    assert workspace.parent == tmp_path
    assert workspace.name.startswith("premium-job1-")
    assert (workspace / "drafts").is_dir()
    assert (workspace / "material" / "articles").is_dir()
