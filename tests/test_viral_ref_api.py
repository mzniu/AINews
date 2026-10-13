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
    monkeypatch.setattr("services.viral_ref.jobs.enrich_blueprint", lambda _p, b: b)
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


def _stub_blueprint(_p):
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
