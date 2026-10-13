"""Tests for publish content preview API."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.db.engine import init_db


def _load_publishing_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "publishing_routes.py"
    spec = importlib.util.spec_from_file_location("publishing_routes_preview", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


def _seed_video(tmp_path: Path, name: str) -> str:
    rel = f"data/videos/{name}.mp4"
    path = tmp_path / "data" / "videos" / f"{name}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake-video")
    return rel


def _seed_cover(tmp_path: Path, name: str) -> str:
    rel = f"data/publish/covers/{name}.jpg"
    path = tmp_path / "data" / "publish" / "covers" / f"{name}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake-cover")
    return rel


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "preview.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    init_db()
    app = FastAPI()
    app.include_router(_load_publishing_router())
    return TestClient(app)


def test_preview_candidate_matches_platform_fields(client, tmp_path):
    from src.db.engine import session_scope
    from src.db.models.ingestion import IngestedArticle, IngestionSource
    from src.db.models.publishing import AutoPublishCandidate

    video = _seed_video(tmp_path, "art-prev")
    cover = _seed_cover(tmp_path, "art-prev")
    draft = {
        "main_line1": "长标题用于抖音",
        "summary": "摘要一段",
        "tags": "#AI #Agent",
        "first_comment": "你怎么看？",
    }

    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-prev",
                slug="src-prev",
                display_name="Preview",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.flush()
        article = IngestedArticle(
            source_id="src-prev",
            canonical_url="https://example.com/preview",
            title="素材库标题",
            generated_video_path=video,
            generated_cover_path=cover,
            video_draft_json=json.dumps(draft, ensure_ascii=False),
        )
        session.add(article)
        session.flush()
        candidate = AutoPublishCandidate(
            article_id=article.id,
            platform="douyin",
            policy_version="1",
            action="publish",
            recommended_action="publish",
            priority=77.5,
            reasons_json='["priority.platform_fit"]',
            status="pending",
        )
        session.add(candidate)
        session.flush()
        candidate_id = candidate.id

    resp = client.get(f"/api/publishing/preview/candidate/{candidate_id}")
    assert resp.status_code == 200
    preview = resp.json()["preview"]
    assert preview["context"] == "candidate"
    assert preview["source_label"] == "live_draft"
    assert preview["publish"]["title"] == "长标题用于抖音"
    assert preview["publish"]["first_comment"] == "你怎么看？"
    assert preview["media"]["video_url"].endswith(".mp4")
    assert preview["media"]["cover_note"]
    assert preview["links"]["ingestion_article"] == f"/ingestion-library?article_id={preview['article_id']}"


def test_preview_candidate_includes_compliance(client, tmp_path):
    from src.db.engine import session_scope
    from src.db.models.ingestion import IngestedArticle, IngestionSource
    from src.db.models.publishing import AutoPublishCandidate

    video = _seed_video(tmp_path, "bad-word")
    cover = _seed_cover(tmp_path, "bad-word")
    draft = {"main_line1": "这是最佳方案", "summary": "摘要", "tags": "AI"}

    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-comp",
                slug="src-comp",
                display_name="Comp",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.flush()
        article = IngestedArticle(
            source_id="src-comp",
            canonical_url="https://example.com/comp",
            title="合规测试",
            generated_video_path=video,
            generated_cover_path=cover,
            video_draft_json=json.dumps(draft, ensure_ascii=False),
        )
        session.add(article)
        session.flush()
        candidate = AutoPublishCandidate(
            article_id=article.id,
            platform="kuaishou",
            policy_version="1",
            action="publish",
            recommended_action="publish",
            priority=1.0,
            reasons_json="[]",
            status="pending",
        )
        session.add(candidate)
        session.flush()
        candidate_id = candidate.id

    resp = client.get(f"/api/publishing/preview/candidate/{candidate_id}")
    assert resp.status_code == 200
    preview = resp.json()["preview"]
    assert preview["compliance"]["ok"] is False
    assert preview["compliance"]["violations"]


def test_preview_job_uses_snapshot(client, tmp_path):
    from src.db.engine import session_scope
    from src.db.models.ingestion import IngestedArticle, IngestionSource
    from src.db.models.publishing import PublishJob, PublisherAccount

    video = _seed_video(tmp_path, "job-prev")
    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-job",
                slug="src-job",
                display_name="Job",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.flush()
        article = IngestedArticle(
            source_id="src-job",
            canonical_url="https://example.com/job",
            title="新标题",
            generated_video_path=video,
            video_draft_json=json.dumps({"main_line1": "新标题"}, ensure_ascii=False),
        )
        session.add(article)
        account = PublisherAccount(
            id="acc-kuaishou",
            platform="kuaishou",
            nickname="ks",
            session_path="data/publish/sessions/ks.json",
            status="active",
        )
        session.add(account)
        session.flush()
        job = PublishJob(
            account_id=account.id,
            video_path=video,
            title="入队快照标题",
            description="快照描述",
            tags_json='["tag1"]',
            source_type="ingestion",
            source_id=article.id,
            status="pending",
        )
        session.add(job)
        session.flush()
        job_id = job.id

    resp = client.get(f"/api/publishing/preview/job/{job_id}")
    assert resp.status_code == 200
    preview = resp.json()["preview"]
    assert preview["source_label"] == "job_snapshot"
    assert preview["publish"]["title"] == "入队快照标题"
    assert preview["publish"]["description"] == "快照描述"
    assert preview["meta"]["job_status"] == "pending"


def test_preview_candidate_without_video_returns_409(client):
    from src.db.engine import session_scope
    from src.db.models.ingestion import IngestedArticle, IngestionSource
    from src.db.models.publishing import AutoPublishCandidate

    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-novid",
                slug="src-novid",
                display_name="NoVid",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.flush()
        article = IngestedArticle(
            source_id="src-novid",
            canonical_url="https://example.com/novid",
            title="无视频",
        )
        session.add(article)
        session.flush()
        candidate = AutoPublishCandidate(
            article_id=article.id,
            platform="kuaishou",
            policy_version="1",
            action="publish",
            recommended_action="publish",
            priority=1.0,
            reasons_json="[]",
            status="pending",
        )
        session.add(candidate)
        session.flush()
        candidate_id = candidate.id

    resp = client.get(f"/api/publishing/preview/candidate/{candidate_id}")
    assert resp.status_code == 409
