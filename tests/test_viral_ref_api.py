from __future__ import annotations

import io
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.viral_ref_routes import router as viral_ref_router
from src.utils.paths import get_data_dir
from services.viral_ref.settings import load_viral_ref_settings
from services.viral_ref.paths import job_blueprint_path, job_meta_path


@pytest.fixture()
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    monkeypatch.setattr("services.viral_ref.jobs.enrich_blueprint", lambda _p, b, **kw: b)
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()
    from src.db.engine import init_db

    init_db()

    app = FastAPI()
    app.include_router(viral_ref_router)
    with TestClient(app) as c:
        yield c

    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()


def _stub_blueprint(_p, **kw):
    return {
        "version": 1,
        "analyzer": "test",
        "duration_sec": 5.0,
        "segments": [{"index": 0, "start_sec": 0, "end_sec": 5, "duration_sec": 5, "role": "hook"}],
        "segment_count": 1,
    }


def test_upload_and_analyze(client, monkeypatch):
    monkeypatch.setattr("services.viral_ref.jobs.build_blueprint", _stub_blueprint)

    files = {"video": ("demo.mp4", io.BytesIO(b"\x00\x00"), "video/mp4")}
    res = client.post("/api/viral-ref/jobs/upload", files=files, data={"title": "测试", "source_platform": "douyin"})
    assert res.status_code == 200
    job = res.json()
    assert job["title"] == "测试"
    assert job["status"] == "uploaded"
    assert job["source_kind"] == "video"
    assert "blueprint" not in job
    job_id = job["id"]

    res2 = client.post("/api/viral-ref/jobs/analyze", json={"job_id": job_id})
    assert res2.status_code == 200
    analyzed = res2.json()
    assert analyzed["status"] == "analyzed"
    assert analyzed["blueprint"]["analyzer"] == "test"
    assert analyzed["blueprint_revision"] == 1
    meta = json.loads(job_meta_path(job_id).read_text(encoding="utf-8"))
    assert "blueprint" not in meta or meta.get("blueprint") is None
    assert job_blueprint_path(job_id).is_file()

    res3 = client.get("/api/viral-ref/jobs")
    assert res3.status_code == 200
    listed = next(j for j in res3.json()["jobs"] if j["id"] == job_id)
    assert "blueprint" not in listed
    assert listed["segment_count"] == 1


def test_concurrent_analyze_409(client, monkeypatch):
    monkeypatch.setattr("services.viral_ref.jobs.build_blueprint", _stub_blueprint)
    files = {"video": ("demo.mp4", io.BytesIO(b"\x00\x00"), "video/mp4")}
    job_id = client.post("/api/viral-ref/jobs/upload", files=files).json()["id"]
    meta_path = job_meta_path(job_id)
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["status"] = "analyzing"
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    res = client.post("/api/viral-ref/jobs/analyze", json={"job_id": job_id})
    assert res.status_code == 409


def test_delete_job(client, monkeypatch):
    monkeypatch.setattr("services.viral_ref.jobs.build_blueprint", _stub_blueprint)
    files = {"video": ("demo.mp4", io.BytesIO(b"\x00\x00"), "video/mp4")}
    job_id = client.post("/api/viral-ref/jobs/upload", files=files).json()["id"]
    res = client.delete(f"/api/viral-ref/jobs/{job_id}")
    assert res.status_code == 200
    assert client.get(f"/api/viral-ref/jobs/{job_id}").status_code == 404


def test_local_queue_and_role_edits(client, monkeypatch):
    from services.viral_ref import jobs

    monkeypatch.setattr(jobs, "build_blueprint", _stub_blueprint)
    monkeypatch.setattr(jobs, "enrich_blueprint", lambda _p, b, **kw: b)
    job = jobs.create_job_from_upload(filename="source.mp4", content=b"video")
    job_id = job["id"]
    jobs.reserve_job(job_id)
    assert client.post(f"/api/viral-ref/jobs/{job_id}/cancel").is_success
    assert jobs.run_reserved(job_id)["status"] == "failed"
    assert client.post("/api/viral-ref/jobs/start", json={"job_id": job_id}).is_success
    result = client.patch(f"/api/viral-ref/jobs/{job_id}", json={"segments": [{"index": 0, "role": "demo"}]}).json()
    assert result["blueprint"]["structure"]["beats"][0]["label"] == "演示"
    assert result["blueprint_revision"] == 2
    assert "演示" in (job_meta_path(job_id).parent / "VIDEO.md").read_text(encoding="utf-8")
    jobs.reserve_job(job_id)
    monkeypatch.setattr(jobs, "_SESSION", "restarted")
    assert jobs.get_job(job_id)["status"] == "failed"
    assert jobs.reserve_job(job_id)["status"] == "analyzing"


def test_resume_api_keeps_local_default_and_honors_start_over(client, monkeypatch):
    from services.viral_ref import jobs

    job_id = jobs.create_job_from_upload(filename="source.mp4", content=b"video")["id"]
    received = []

    def run(job_id, local_only=True, resume=True):
        received.append((local_only, resume))
        jobs.cancel_job(job_id)
        original(job_id)

    original = jobs.run_reserved
    monkeypatch.setattr(jobs, "run_reserved", run)
    for extra in ({}, {"resume": False}, {"vision": True}):
        client.post("/api/viral-ref/jobs/start", json={"job_id": job_id, **extra}).raise_for_status()
    assert received == [(True, True), (True, False), (False, True)]
