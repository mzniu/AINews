"""Import local video by absolute path (desktop file picker)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from web_server import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AINEWS_RESOURCE_DIR", str(tmp_path))
    from src.utils import paths as paths_mod
    from src.utils import config as config_mod

    paths_mod.get_resource_dir.cache_clear()
    paths_mod.get_data_dir.cache_clear()
    config_mod.Config.DATA_DIR = paths_mod.get_data_dir()
    return TestClient(app)


def test_import_local_video_path_copies_file(client, tmp_path):
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"\x00\x00\x00\x20ftypmp42")

    resp = client.post("/api/import-local-video-path", json={"source_path": str(source)})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is True
    assert body["video_path"].startswith("/data/local_uploads/")
    rel = body["video_path"].lstrip("/")
    stored = tmp_path / rel.replace("/", "\\") if "\\" in str(tmp_path) else tmp_path / Path(rel)
    assert stored.is_file()
