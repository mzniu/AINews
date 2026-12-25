"""VideoStudio REST adapter. HTTP is faked; the client builds the real requests."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from services.videostudio_client import (
    FAST_DURATION_FIELD,
    FAST_HEIGHT_FIELD,
    FAST_IMAGE_FIELD,
    FAST_PROMPT_FIELD,
    FAST_WIDTH_FIELD,
    FAST_WORKFLOW,
    VideoStudioClient,
    VideoStudioError,
)


class _Response:
    def __init__(self, status: int, payload=None, content: bytes = b""):
        self.status_code = status
        self.ok = 200 <= status < 300
        self._payload = payload
        self.content = content
        self.text = "" if payload is None else json.dumps(payload)

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def iter_content(self, chunk_size=0):
        yield self.content


def _client(session, base="https://videostudio.alading.tech") -> VideoStudioClient:
    return VideoStudioClient(api_key="secret", base_url=base, session=session)


def test_create_job_posts_workflow_params_and_api_key():
    session = MagicMock()
    session.post.return_value = _Response(201, {"job_id": "job-1", "status": "queued"})

    created = _client(session).create_job(
        workflow="minimax_h3_r2v_v5_fast",
        params={"664:prompt": "a bottle", "132:value": 10},
        files={"137:image": "ref.png"},
    )

    assert created["job_id"] == "job-1"
    session.post.assert_called_once_with(
        "https://videostudio.alading.tech/v1/jobs",
        headers={"X-API-Key": "secret"},
        json={
            "workflow": "minimax_h3_r2v_v5_fast",
            "params": {"664:prompt": "a bottle", "132:value": 10},
            "files": {"137:image": "ref.png"},
        },
        timeout=60,
    )


def test_docs_url_is_normalized_to_the_api_host():
    session = MagicMock()
    session.get.return_value = _Response(
        200, {"status": "ok", "backend_reachable": True, "workflows_loaded": 2}
    )

    health = _client(session, "https://videostudio.alading.tech/api/").health()

    assert health["backend_reachable"] is True
    session.get.assert_called_once_with(
        "https://videostudio.alading.tech/v1/health",
        headers={"X-API-Key": "secret"},
        timeout=60,
    )


def test_missing_api_key_is_rejected_before_any_request():
    with pytest.raises(VideoStudioError, match="VIDEOSTUDIO_API_KEY"):
        VideoStudioClient(api_key="  ")


def test_upload_uses_original_filename_as_the_library_handle(tmp_path: Path):
    image = tmp_path / "protein.gif"
    image.write_bytes(b"GIF89a")
    session = MagicMock()
    session.post.return_value = _Response(
        201,
        {"name": "protein.gif", "size": 6, "content_type": "image/gif", "updated_at": "t"},
    )

    uploaded = _client(session).upload_file(image)

    assert uploaded["name"] == "protein.gif"
    args, kwargs = session.post.call_args
    assert args[0] == "https://videostudio.alading.tech/v1/files"
    handle = kwargs["files"]["file"]
    assert handle[0] == "protein.gif"
    assert handle[2] == "image/gif"


def test_http_error_keeps_status_and_detail():
    session = MagicMock()
    session.post.return_value = _Response(400, {"detail": "137:image is required"})

    with pytest.raises(VideoStudioError, match="137:image is required") as caught:
        _client(session).create_job(workflow="minimax_h3_r2v_v5_fast")

    assert caught.value.status_code == 400


def test_optimize_prompt_posts_duration_and_bound_files():
    session = MagicMock()
    session.post.return_value = _Response(
        200,
        {
            "prompt": "english six-part prompt",
            "duration": 10,
            "vision": True,
            "mode": "ref2va",
            "pictures": ["<Picture 1>"],
        },
    )

    out = _client(session).optimize_prompt(
        "蛋白质缓慢旋转",
        duration=10,
        files={"137:image": "protein.gif"},
    )

    assert out["prompt"] == "english six-part prompt"
    session.post.assert_called_once_with(
        "https://videostudio.alading.tech/v1/prompts/optimize",
        headers={"X-API-Key": "secret"},
        json={
            "prompt": "蛋白质缓慢旋转",
            "duration": 10,
            "files": {"137:image": "protein.gif"},
        },
        timeout=60,
    )


def test_wait_polls_until_done(monkeypatch):
    session = MagicMock()
    session.get.side_effect = [
        _Response(200, _job("queued", 0)),
        _Response(200, _job("running", 0.4)),
        _Response(200, _job("done", 1, media_url="/v1/jobs/job-1/media")),
    ]
    monkeypatch.setattr("services.videostudio_client.time.sleep", lambda _seconds: None)

    detail = _client(session).wait("job-1", timeout=30, interval=0)

    assert detail["status"] == "done"
    assert session.get.call_count == 3


def test_wait_stops_when_the_job_fails(monkeypatch):
    session = MagicMock()
    session.get.return_value = _Response(200, _job("failed", 1, error="backend exploded"))
    monkeypatch.setattr("services.videostudio_client.time.sleep", lambda _seconds: None)

    with pytest.raises(VideoStudioError, match="backend exploded"):
        _client(session).wait("job-1", timeout=30, interval=0)

    assert session.get.call_count == 1


def test_download_media_writes_the_mp4(tmp_path: Path):
    session = MagicMock()
    session.get.return_value = _Response(200, content=b"mp4-bytes")
    dest = tmp_path / "out" / "clip.mp4"

    written = _client(session).download_media("job-1", dest)

    assert written.read_bytes() == b"mp4-bytes"
    session.get.assert_called_once_with(
        "https://videostudio.alading.tech/v1/jobs/job-1/media",
        headers={"X-API-Key": "secret"},
        params={"download": "true"},
        timeout=60,
        stream=True,
    )


def test_generate_from_image_uploads_optimizes_submits_and_downloads(tmp_path: Path, monkeypatch):
    image = tmp_path / "ref.webp"
    image.write_bytes(b"webp")
    dest = tmp_path / "clip.mp4"
    session = MagicMock()
    session.post.side_effect = [
        _Response(201, {"name": "ref.webp", "size": 4, "content_type": "image/webp", "updated_at": "t"}),
        _Response(200, {"prompt": "optimized", "duration": 10, "vision": False}),
        _Response(201, {"job_id": "job-9", "status": "queued"}),
    ]
    session.get.side_effect = [
        _Response(200, _job("done", 1, media_url="https://example/media")),
        _Response(200, content=b"video"),
    ]
    monkeypatch.setattr("services.videostudio_client.time.sleep", lambda _seconds: None)

    result = _client(session).generate_from_image(
        image,
        "机器人抱着篮子走过房间",
        dest,
        duration=10,
        width=768,
        height=1344,
    )

    assert result["job_id"] == "job-9"
    assert result["prompt"] == "optimized"
    assert dest.read_bytes() == b"video"
    submit = session.post.call_args_list[2].kwargs["json"]
    assert submit["workflow"] == FAST_WORKFLOW
    assert submit["params"][FAST_PROMPT_FIELD] == "optimized"
    assert submit["params"][FAST_DURATION_FIELD] == 10
    assert submit["params"][FAST_WIDTH_FIELD] == 768
    assert submit["params"][FAST_HEIGHT_FIELD] == 1344
    assert submit["files"][FAST_IMAGE_FIELD] == "ref.webp"


def test_client_from_env_reads_the_key(monkeypatch):
    monkeypatch.setenv("VIDEOSTUDIO_API_KEY", "from-env")
    monkeypatch.setenv("VIDEOSTUDIO_BASE_URL", "https://videostudio.alading.tech/api")
    session = MagicMock()
    session.get.return_value = _Response(
        200, {"status": "ok", "backend_reachable": True, "workflows_loaded": 2}
    )

    from services.videostudio_client import client_from_env

    client_from_env(session=session).health()

    assert session.get.call_args.kwargs["headers"]["X-API-Key"] == "from-env"
    assert session.get.call_args.args[0] == "https://videostudio.alading.tech/v1/health"


def _job(status: str, progress: float, error: str | None = None, media_url: str | None = None) -> dict:
    return {
        "id": "job-1",
        "workflow": FAST_WORKFLOW,
        "status": status,
        "progress": progress,
        "error": error,
        "output_filename": "out.mp4" if status == "done" else None,
        "media_url": media_url,
        "created_at": "t",
        "updated_at": "t",
    }
