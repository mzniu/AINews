from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.viral_ref_routes import router as viral_ref_router
from services.viral_ref.script_analyze import (
    SCRIPT_ANALYZER,
    build_script_blueprint,
    estimate_duration_sec,
    rule_split_script,
    validate_script_text,
)
from services.viral_ref.settings import load_viral_ref_settings
from services.viral_ref.paths import job_script_path, job_video_path
from src.utils.paths import get_data_dir

SAMPLE = (
    "今天这条消息很多人没看懂，其实核心就三句。\n\n"
    "第一，政策落地了。第二，产业会跟进。第三，普通人该怎么做？\n\n"
    "点赞收藏，我下条细讲方法。"
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    monkeypatch.setattr("services.viral_ref.script_analyze.llm_split_script", lambda *_a, **_k: None)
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


def test_validate_script_length():
    with pytest.raises(ValueError, match="太短"):
        validate_script_text("短")
    with pytest.raises(ValueError, match="太长"):
        validate_script_text("字" * 5000)


def test_rule_split_hook_cta():
    parts = rule_split_script(SAMPLE, max_slots=5)
    assert parts[0]["role"] == "hook"
    assert parts[-1]["role"] == "cta"
    assert all(p["speech_text"] and p["visual_query"] for p in parts)


def test_build_script_blueprint_rule_fallback(monkeypatch):
    monkeypatch.setattr("services.viral_ref.script_analyze.llm_split_script", lambda *_a, **_k: None)
    bp = build_script_blueprint(SAMPLE)
    assert bp["analyzer"] == SCRIPT_ANALYZER
    assert bp["segment_count"] >= 2
    assert bp["duration_sec"] == pytest.approx(sum(s["duration_sec"] for s in bp["segments"]))
    assert estimate_duration_sec("一二三四五六七八九十") > 0


def test_from_script_creates_analyzed_job_without_video(client):
    res = client.post(
        "/api/viral-ref/jobs/from-script",
        json={"text": SAMPLE, "title": "口播拆解", "source_platform": "douyin"},
    )
    assert res.status_code == 200, res.text
    job = res.json()
    assert job["source_kind"] == "script"
    assert job["status"] == "analyzed"
    assert job["video_url"] is None
    assert job["blueprint"]["analyzer"] == SCRIPT_ANALYZER
    assert job["script_text"].startswith("今天这条消息")
    job_id = job["id"]
    assert job_script_path(job_id).is_file()
    assert not job_video_path(job_id).is_file()

    listed = client.get("/api/viral-ref/jobs").json()["jobs"]
    row = next(j for j in listed if j["id"] == job_id)
    assert row["source_kind"] == "script"
    assert "blueprint" not in row


def test_from_script_rejects_short_text(client):
    res = client.post("/api/viral-ref/jobs/from-script", json={"text": "太短了"})
    assert res.status_code == 400
