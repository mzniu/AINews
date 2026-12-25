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


def test_apply_video_draft_patch_keeps_overlong_titles():
    long_main = "盖蒂家族孙子创业三十年图库公司终于要破产了"
    long_line2 = "网友：营收刚创新高 怎么还破产"
    long_short = "盖蒂孙子创办的图库公司要破产了！"
    long_sub = "图库生意没崩 崩的是当年借钱买公司"
    long_sub2 = "营收创新高却破产 该怪债还是怪经营"
    draft = {
        "main_line1": "旧",
        "main_line2": "",
        "short_title": "",
        "sub_title": "",
        "sub_title2": "",
    }
    apply_video_draft_patch(
        draft,
        {
            "main_line1": long_main,
            "main_line2": long_line2,
            "short_title": long_short,
            "sub_title": long_sub,
            "sub_title2": long_sub2,
        },
    )
    assert draft["main_line1"] == long_main
    assert draft["main_line2"] == long_line2
    assert draft["short_title"] == long_short
    assert draft["sub_title"] == long_sub
    assert draft["sub_title2"] == long_sub2


def test_apply_video_draft_patch_marks_edited():
    draft = {
        "main_line1": "旧",
        "playbook_attribution": "playbook",
        "playbook_version_id": "ver1",
        "copy_draft_id": "draft1",
    }
    apply_video_draft_patch(draft, {"main_line1": "新主标题一行"})
    assert draft["main_line1"] == "新主标题一行"
    assert draft["playbook_attribution"] == "edited"


def test_apply_video_draft_patch_without_lineage_marks_regenerated():
    draft = {"main_line1": "旧", "playbook_attribution": "playbook"}
    apply_video_draft_patch(draft, {"main_line1": "新主标题一行"})
    assert draft["playbook_attribution"] == "regenerated"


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
    assert vd["playbook_attribution"] == "regenerated"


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


def test_regenerate_poster_draft_uses_poster_editorial_generator(monkeypatch):
    from types import SimpleNamespace

    from services.ingestion.video_draft_regenerate import regenerate_video_draft_content

    article = SimpleNamespace(
        title="官方 Agent 教程上线",
        content_text="官方 Agent 教程上线，开发者可按步骤接入工作流。",
        summary="",
        video_draft_json=json.dumps({"poster_copy": {"publish_caption": "旧发布文案"}}),
        video_draft_generated_at=None,
    )

    class Session:
        def commit(self):
            pass

        def refresh(self, _article):
            pass

    monkeypatch.setattr(
        "services.ingestion.video_draft_regenerate.generate_video_content",
        lambda **_: (_ for _ in ()).throw(AssertionError("generic generator should not run")),
    )
    monkeypatch.setattr(
        "services.ingestion.video_draft_regenerate.generate_poster_copy",
        lambda **_: {
            "cover_lines": [{"text": "教程上线", "role": "result"}],
            "title_lines": ["教程上线", "开发者可按步骤接入"],
            "body_lines": ["官方教程说明了接入步骤。"],
            "publish_caption": "官方教程上线，开发者可按步骤接入。#AI",
            "source_label": "OFFICIAL · Test",
        },
    )
    regenerate_video_draft_content(Session(), article)
    draft = json.loads(article.video_draft_json)
    assert draft["poster_copy"]["publish_caption"].startswith("官方教程上线")


def test_tag_only_edit_keeps_generated_poster_copy():
    draft = {
        "main_line1": "自动标题",
        "poster_copy": {"manual_edit": False, "publish_caption": "自动发布文案"},
    }
    apply_video_draft_patch(draft, {"tags": "#新标签"})
    assert draft["poster_copy"]["manual_edit"] is False


def test_saving_unchanged_poster_text_keeps_generated_caption():
    draft = {
        "main_line1": "自动标题",
        "summary": "自动正文",
        "poster_copy": {"manual_edit": False, "publish_caption": "自动发布文案"},
    }
    apply_video_draft_patch(
        draft,
        {"main_line1": "自动标题", "summary": "自动正文"},
    )
    assert draft["poster_copy"]["manual_edit"] is False
