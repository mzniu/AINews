from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.viral_ref_routes import router as viral_ref_router
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import IngestedArticle, IngestionSource
from src.utils.paths import get_data_dir
from services.viral_ref.settings import load_viral_ref_settings
from services.viral_ref.links import snapshot_is_aligned


@pytest.fixture()
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{(tmp_path / 'links.db').as_posix()}")
    monkeypatch.setattr("services.viral_ref.jobs.enrich_blueprint", lambda _p, b, **kw: b)
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="src1",
            slug="src1",
            display_name="Test",
            adapter_class="aitnt_news",
            enabled=True,
            schedule_cron="0 * * * *",
        )
    )
    session.commit()
    session.add(
        IngestedArticle(
            id="art1",
            source_id="src1",
            canonical_url="https://example.com/1",
            title="Test",
            content_text="body",
        )
    )
    session.commit()
    session.close()

    app = FastAPI()
    app.include_router(viral_ref_router)
    with TestClient(app) as c:
        yield c
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()


def _analyzed_job(client, monkeypatch, title="ref"):
    monkeypatch.setattr(
        "services.viral_ref.jobs.build_blueprint",
        lambda _p, **kw: {
            "version": 1,
            "analyzer": "test",
            "duration_sec": 5.0,
            "segments": [{"index": 0, "start_sec": 0, "end_sec": 5, "duration_sec": 5, "role": "hook"}],
            "segment_count": 1,
        },
    )
    files = {"video": ("demo.mp4", io.BytesIO(b"\x00"), "video/mp4")}
    job_id = client.post("/api/viral-ref/jobs/upload", files=files, data={"title": title}).json()["id"]
    client.post("/api/viral-ref/jobs/analyze", json={"job_id": job_id})
    return job_id


def test_upsert_replace_and_unbind(client, monkeypatch):
    job_a = _analyzed_job(client, monkeypatch, "A")
    job_b = _analyzed_job(client, monkeypatch, "B")
    res = client.put("/api/viral-ref/articles/art1/link", json={"job_id": job_a})
    assert res.status_code == 200
    assert res.json()["job_id"] == job_a
    assert res.json()["aligned"] is False

    res2 = client.put("/api/viral-ref/articles/art1/link", json={"job_id": job_b})
    assert res2.status_code == 200
    body = res2.json()
    assert body["job_id"] == job_b
    assert body["replaced_from_job_id"] == job_a

    got = client.get("/api/viral-ref/articles/art1/link")
    assert got.status_code == 200
    assert got.json()["job_id"] == job_b

    un = client.delete("/api/viral-ref/articles/art1/link")
    assert un.status_code == 200
    empty = client.get("/api/viral-ref/articles/art1/link")
    assert empty.status_code == 200
    assert empty.json()["linked"] is False


def test_snapshot_aligned_requires_revision_and_live_link():
    link = {"job_id": "abc"}
    job = {"status": "analyzed", "blueprint_revision": 2}
    snap = {"job_id": "abc", "blueprint_revision": 2}
    assert snapshot_is_aligned(link=link, snapshot=snap, job=job) is True
    assert snapshot_is_aligned(link=None, snapshot=snap, job=job) is False
    assert snapshot_is_aligned(link=link, snapshot=snap, job={**job, "blueprint_revision": 3}) is False
    assert snapshot_is_aligned(link=link, snapshot={"job_id": "abc", "blueprint_revision": 1}, job=job) is False
