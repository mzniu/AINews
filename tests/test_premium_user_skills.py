from pathlib import Path

import pytest

from services.premium_video.user_skills import (
    collect_from_workspace,
    delete_user_skill,
    list_user_skills,
    publish_into_workspace,
    save_user_skill,
    skill_slug,
)


@pytest.fixture(autouse=True)
def _clear_data_dir_cache():
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    yield
    get_data_dir.cache_clear()


def test_user_skill_is_published_and_collected(monkeypatch, tmp_path):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    save_user_skill("开场扫光", "开场镜头从左向右扫一道光，再出片。")
    workspace = tmp_path / "turn"
    publish_into_workspace(workspace)
    written = (workspace / "skills" / "user" / "开场扫光.md").read_text(encoding="utf-8")
    assert "开场镜头" in written
    assert "开场扫光" in (workspace / "skills" / "user" / "index.md").read_text(encoding="utf-8")

    extra = workspace / "skills" / "user" / "收尾停顿.md"
    extra.write_text("# 收尾停顿\n\n最后一句停一拍再切。\n", encoding="utf-8")
    collect_from_workspace(workspace)
    names = {row["name"] for row in list_user_skills()}
    assert names == {"开场扫光", "收尾停顿"}
    delete_user_skill("收尾停顿")
    assert {row["name"] for row in list_user_skills()} == {"开场扫光"}


def test_skill_name_rejects_a_path():
    with pytest.raises(ValueError):
        skill_slug("../secrets")
    with pytest.raises(ValueError):
        skill_slug("")
