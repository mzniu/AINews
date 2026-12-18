from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi import HTTPException

from api.routes import main_routes
from src.utils.config import Config
from src.utils import paths as paths_module


@pytest.fixture
def upload_client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("AINEWS_RESOURCE_DIR", str(tmp_path))
    paths_module.get_resource_dir.cache_clear()
    paths_module.get_data_dir.cache_clear()
    monkeypatch.setattr(Config, "DATA_DIR", paths_module.get_data_dir())

    app = FastAPI()
    app.include_router(main_routes.router)
    with TestClient(app) as client:
        yield client, data_dir


def _uploaded_files(data_dir: Path) -> list[Path]:
    return sorted((data_dir / "local_uploads").glob("*/*"))


def test_stream_upload_preserves_response_and_file_contents(upload_client):
    client, data_dir = upload_client
    payload = b"\x00\x00\x00\x20ftypmp42" + b"payload" * 1000

    response = client.post(
        "/upload-local-video",
        files={"video": ("clip.mp4", payload, "video/mp4")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is True
    assert body["message"] == "视频上传成功"
    assert body["filename"] == "clip.mp4"
    assert re.fullmatch(
        r"/data/local_uploads/\d{8}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.mp4",
        body["video_path"],
    )
    assert body["size"] == len(payload)
    assert body["video_path"] == body["image_path"]
    stored = data_dir / body["video_path"].removeprefix("/data/")
    assert stored.read_bytes() == payload
    assert len(_uploaded_files(data_dir)) == 1


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        ("clip.mp4", "video/mp4"),
        ("clip.webm", "video/webm"),
        ("clip.mov", "video/quicktime; codecs=avc1"),
        ("clip.avi", "video/x-msvideo"),
        ("clip.mkv", "video/x-matroska"),
        ("clip.mp4", "application/octet-stream"),
    ],
)
def test_stream_upload_accepts_supported_video_types(upload_client, filename, content_type):
    client, _data_dir = upload_client
    response = client.post(
        "/upload-local-video",
        files={"video": (filename, b"video payload", content_type)},
    )

    assert response.status_code == 200, response.text
    assert response.json()["filename"] == filename
    assert response.json()["size"] == len(b"video payload")


@pytest.mark.parametrize(
    ("filename", "content_type"),
    [
        ("clip.mp4", "application/pdf"),
        ("clip.ogg", "video/ogg"),
        ("clip.txt", "application/octet-stream"),
    ],
)
def test_stream_upload_rejects_unsupported_mime_and_extension(
    upload_client, filename, content_type
):
    client, _data_dir = upload_client
    response = client.post(
        "/upload-local-video",
        files={"video": (filename, b"video payload", content_type)},
    )

    assert response.status_code == 400
    assert "不支持的视频格式" in response.json()["detail"]


def test_stream_upload_accepts_exact_limit_and_rejects_one_extra_byte(
    upload_client, monkeypatch
):
    _client, data_dir = upload_client
    limit = main_routes._LOCAL_VIDEO_MAX_BYTES
    assert limit == 200 * 1024 * 1024

    class RepeatingSource:
        def __init__(self, length: int):
            self.remaining = length
            self.block = b"x" * (1024 * 1024)

        def read(self, size: int) -> bytes:
            count = min(size, self.remaining)
            self.remaining -= count
            return self.block if count == len(self.block) else self.block[:count]

    class CountingWriter:
        def __init__(self):
            self.total = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def write(self, chunk: bytes) -> int:
            self.total += len(chunk)
            return len(chunk)

    writers = []
    original_open = Path.open

    def sink_open(path: Path, *args, **kwargs):
        if path.suffix == ".part":
            writer = CountingWriter()
            writers.append(writer)
            return writer
        return original_open(path, *args, **kwargs)

    replacements = []
    monkeypatch.setattr(Path, "open", sink_open)
    monkeypatch.setattr(os, "replace", lambda source, destination: replacements.append((source, destination)))

    result = main_routes._persist_local_upload_stream(
        source=RepeatingSource(limit),
        original_name="exact.mp4",
        ext=".mp4",
    )
    assert result["size"] == limit
    assert writers[-1].total == limit
    assert len(replacements) == 1

    with pytest.raises(HTTPException) as exc_info:
        main_routes._persist_local_upload_stream(
            source=RepeatingSource(limit + 1),
            original_name="too-large.mp4",
            ext=".mp4",
        )
    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "文件大小超过200MB限制"
    assert writers[-1].total == limit
    assert len(replacements) == 1
    assert list((data_dir / "local_uploads").glob("*/*.part")) == []


def test_stream_upload_cleans_temporary_file_after_io_failure(upload_client, monkeypatch):
    client, data_dir = upload_client

    def fail_replace(_source, _destination):
        raise OSError("disk write failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    response = client.post(
        "/upload-local-video",
        files={"video": ("clip.mp4", b"payload", "video/mp4")},
    )

    assert response.status_code == 500
    assert "disk write failed" in response.json()["detail"]
    assert _uploaded_files(data_dir) == []
    assert list((data_dir / "local_uploads").glob("*/*.part")) == []


def test_video_upload_can_fall_back_to_legacy_buffered_path(upload_client, monkeypatch):
    client, data_dir = upload_client
    payload = b"legacy upload payload"
    monkeypatch.setenv("AINEWS_LOCAL_VIDEO_STREAM_UPLOAD", "0")
    monkeypatch.setattr(
        main_routes,
        "_persist_local_upload_stream",
        lambda **_kwargs: pytest.fail("streaming path should be disabled"),
    )

    response = client.post(
        "/upload-local-video",
        files={"video": ("clip.mp4", payload, "video/mp4")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["size"] == len(payload)
    stored = data_dir / body["video_path"].removeprefix("/data/")
    assert stored.read_bytes() == payload
    assert len(_uploaded_files(data_dir)) == 1
    assert list((data_dir / "local_uploads").glob("*/*.part")) == []


def test_stream_upload_cleans_temporary_file_when_source_read_fails(
    upload_client, monkeypatch
):
    _client, data_dir = upload_client
    monkeypatch.setattr(os, "replace", lambda *_args: pytest.fail("unexpected replace"))

    class BrokenSource:
        def __init__(self):
            self.calls = 0

        def read(self, _size: int) -> bytes:
            self.calls += 1
            if self.calls == 1:
                return b"partial"
            raise OSError("source read failed")

    with pytest.raises(OSError, match="source read failed"):
        main_routes._persist_local_upload_stream(
            source=BrokenSource(),
            original_name="broken.mp4",
            ext=".mp4",
        )
    assert _uploaded_files(data_dir) == []
    assert list((data_dir / "local_uploads").glob("*/*.part")) == []
