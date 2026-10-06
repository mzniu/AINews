from __future__ import annotations

import os

from src.app_version import get_app_version


def test_get_app_version_prefers_env(monkeypatch):
    monkeypatch.setenv("AINEWS_APP_VERSION", "9.9.9")
    assert get_app_version() == "9.9.9"


def test_get_app_version_prefers_bundled_over_user_config(tmp_path, monkeypatch):
    monkeypatch.delenv("AINEWS_APP_VERSION", raising=False)
    resource = tmp_path / "app"
    (resource / "config").mkdir(parents=True)
    (resource / "config" / "app_version.txt").write_text("1.0.19\n", encoding="utf-8")
    monkeypatch.setenv("AINEWS_RESOURCE_DIR", str(resource))
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    user_cfg = tmp_path / "data" / "config"
    user_cfg.mkdir(parents=True)
    (user_cfg / "app_version.txt").write_text("1.0.17\n", encoding="utf-8")
    from src.utils.paths import get_data_dir, get_resource_dir

    get_data_dir.cache_clear()
    get_resource_dir.cache_clear()
    assert get_app_version() == "1.0.19"
