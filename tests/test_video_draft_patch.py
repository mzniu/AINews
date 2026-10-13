"""PATCH /api/ingestion/articles/{id}/video-draft — edit copy before re-render."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.ingestion.registry import sync_sources_to_db
from services.ingestion.video_draft_patch import apply_video_draft_patch
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import IngestedArticle


def _load_ingestion_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_vdraft", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "vdraft.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    init_db()
    with get_session_factory()() as session:
        sync_sources_to_db(session)
        session.add(
            IngestedArticle(
                id="art_vd",
                source_id="aitnt_travel",
                canonical_url="https://example.com/vd",
                title="原标题",
                content_text="正文足够长，用于重新生成成片文案测试。",
                video_draft_json=json.dumps(
                    {
                        "main_line1": "旧主标题",
                        "main_line2": "",
                        "short_title": "旧短标题",
                        "playbook_attribution": "playbook",
                    },
                    ensure_ascii=False,
                ),
            )
        )
        session.commit()
    app = FastAPI()
    app.include_router(_load_ingestion_router())
    return TestClient(app)


def test_apply_video_draft_patch_marks_edited():
    draft = {"main_line1": "旧", "playbook_attribution": "playbook"}
    apply_video_draft_patch(draft, {"main_line1": "新主标题一行"})
    assert draft["main_line1"] == "新主标题一行"
    assert draft["playbook_attribution"] == "edited"


def test_patch_video_draft_route(client):
    resp = client.patch(
        "/api/ingestion/articles/art_vd/video-draft",
        json={
            "main_line1": "GLM-5.3 上线 Bedrock",
            "main_line2": "智谱官方公告",
            "short_title": "GLM53 Bedrock",
            "summary": "摘要测试",
        },
    )
    assert resp.status_code == 200
    vd = resp.json()["video_draft"]
    assert vd["main_line1"] == "GLM-5.3 上线 Bedrock"
    assert vd["main_line2"] == "智谱官方公告"
    assert vd["playbook_attribution"] == "edited"


def test_regenerate_video_draft_route(client, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_draft_regenerate.generate_video_content",
        lambda **kwargs: {
            "main_line1": "新主标题",
            "short_title": "新短标题",
            "summary": "小牛说：新摘要内容足够长用于测试展示。",
            "model": "test-model",
        },
    )
    resp = client.post("/api/ingestion/articles/art_vd/video-draft/regenerate")
    assert resp.status_code == 200
    body = resp.json()
    assert body["video_draft"]["main_line1"] == "新主标题"
    assert body["video_draft"]["playbook_attribution"] == "regenerated"
