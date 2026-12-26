from __future__ import annotations

import io
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.ingestion_routes import router as ingestion_router
from api.routes.viral_ref_routes import router as viral_ref_router
from services.ingestion.video_image_selection import VideoImageSelectionResult
from services.viral_ref.durations import clip_durations_for_render
from services.viral_ref.remix import collapse_segments, target_clip_durations
from services.viral_ref.settings import load_viral_ref_settings
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import IngestedArticle, IngestionSource, MediaGenerationJob
from src.utils.paths import get_data_dir


def test_collapse_keeps_hook_cta():
    segs = [
        {"index": 0, "duration_sec": 2, "role": "hook"},
        {"index": 1, "duration_sec": 1, "role": "body"},
        {"index": 2, "duration_sec": 1, "role": "body"},
        {"index": 3, "duration_sec": 1, "role": "body"},
        {"index": 4, "duration_sec": 2, "role": "cta"},
    ]
    out = collapse_segments(segs, 3)
    assert len(out) == 3
    assert out[0]["role"] == "hook"
    assert out[-1]["role"] == "cta"


def test_durations_scale_cap():
    segs = [{"duration_sec": 10}, {"duration_sec": 10}]
    durs = target_clip_durations(segs, max_total_sec=10, scale_cap=1.0)
    assert sum(durs) == pytest.approx(10.0)
    assert clip_durations_for_render(image_count=2, template=None, draft=None, aligned=False)
    aligned = clip_durations_for_render(
        image_count=2,
        template=None,
        draft={"viral_ref": {"target_clip_durations": [1.5, 2.5]}},
        aligned=True,
    )
    assert aligned == [1.5, 2.5]
    inert = clip_durations_for_render(
        image_count=2,
        template=None,
        draft={"viral_ref": {"target_clip_durations": [1.5, 2.5]}},
        aligned=False,
    )
    assert inert != [1.5, 2.5]


@pytest.fixture()
def app_client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{(tmp_path / 'r.db').as_posix()}")
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()
    init_db()
    session = get_session_factory()()
    session.add(IngestionSource(id="src1", slug="src1", display_name="T", adapter_class="aitnt_news", enabled=True, schedule_cron="0 * * * *"))
    session.commit()
    session.add(IngestedArticle(id="art1", source_id="src1", canonical_url="https://e.com/1", title="标题数字99", content_text="正文" * 20))
    session.commit()
    session.close()

    monkeypatch.setattr("services.viral_ref.jobs.enrich_blueprint", lambda _p, b, **kw: b)
    monkeypatch.setattr(
        "services.viral_ref.jobs.build_blueprint",
        lambda _p, **kw: {
            "version": 1,
            "analyzer": "test",
            "duration_sec": 8.0,
            "segments": [
                {"index": 0, "start_sec": 0, "end_sec": 2, "duration_sec": 2, "role": "hook"},
                {"index": 1, "start_sec": 2, "end_sec": 6, "duration_sec": 4, "role": "body"},
                {"index": 2, "start_sec": 6, "end_sec": 8, "duration_sec": 2, "role": "cta"},
            ],
            "segment_count": 3,
        },
    )
    monkeypatch.setattr(
        "services.viral_ref.remix.generate_video_content",
        lambda **kwargs: {"main_line1": "测主标题", "summary": "摘要"},
        raising=False,
    )
    monkeypatch.setattr(
        "services.content_generation_service.generate_video_content",
        lambda **kwargs: {"main_line1": "测主标题", "summary": "摘要"},
    )
    monkeypatch.setattr(
        "services.viral_ref.remix.select_video_flash_images",
        lambda *a, **k: VideoImageSelectionResult(ok=True, images=[{"local_path": "/data/x.jpg"}] * 3),
    )
    monkeypatch.setattr(
        "services.viral_ref.remix.filter_renderable_image_dicts",
        lambda imgs: imgs,
    )

    app = FastAPI()
    app.include_router(viral_ref_router)
    app.include_router(ingestion_router)
    with TestClient(app) as c:
        yield c
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()


def _job(client):
    files = {"video": ("demo.mp4", io.BytesIO(b"\x00"), "video/mp4")}
    job_id = client.post("/api/viral-ref/jobs/upload", files=files).json()["id"]
    client.post("/api/viral-ref/jobs/analyze", json={"job_id": job_id})
    return job_id


def test_generate_draft_from_script_includes_slot_queries(app_client, monkeypatch):
    monkeypatch.setattr("services.viral_ref.script_analyze.llm_split_script", lambda *_a, **_k: None)
    text = (
        "今天这条消息很多人没看懂，其实核心就三句。\n\n"
        "第一，政策落地了。第二，产业会跟进。第三，普通人该怎么做？\n\n"
        "点赞收藏，我下条细讲方法。"
    )
    res = app_client.post("/api/viral-ref/jobs/from-script", json={"text": text, "title": "口播"})
    assert res.status_code == 200, res.text
    job_id = res.json()["id"]
    assert app_client.put("/api/viral-ref/articles/art1/link", json={"job_id": job_id}).status_code == 200
    draft_res = app_client.post("/api/viral-ref/articles/art1/generate-draft", json={"confirm_overwrite": True})
    assert draft_res.status_code == 200, draft_res.text
    snap = draft_res.json()["draft"]["viral_ref"]
    assert snap["source_kind"] == "script"
    assert snap["job_id"] == job_id
    assert snap.get("slot_queries")


def test_generate_draft_does_not_enqueue(app_client):
    job_id = _job(app_client)
    assert app_client.put("/api/viral-ref/articles/art1/link", json={"job_id": job_id}).status_code == 200
    res = app_client.post("/api/viral-ref/articles/art1/generate-draft", json={"confirm_overwrite": False})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["media_jobs"] == 0
    assert body["draft"]["viral_ref"]["job_id"] == job_id
    session = get_session_factory()()
    assert session.query(MediaGenerationJob).count() == 0
    session.close()


def test_stale_render_409_then_enqueue_when_aligned(app_client):
    job_id = _job(app_client)
    app_client.put("/api/viral-ref/articles/art1/link", json={"job_id": job_id})
    stale = app_client.post("/api/ingestion/articles/art1/render-media")
    assert stale.status_code == 409
    app_client.post("/api/viral-ref/articles/art1/generate-draft", json={"confirm_overwrite": False})
    ok = app_client.post("/api/ingestion/articles/art1/render-media")
    assert ok.status_code == 200, ok.text
    assert ok.json()["enqueued"] is True
    session = get_session_factory()()
    assert session.query(MediaGenerationJob).count() == 1
    session.close()
