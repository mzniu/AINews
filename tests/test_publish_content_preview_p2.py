"""P2: preview error mapping, live draft labeling, multi-platform job switch."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.publishing.content_preview import ContentPreviewError
from src.db.engine import init_db


def _load_publishing_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "publishing_routes.py"
    spec = importlib.util.spec_from_file_location("publishing_routes_p2", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


def _seed_video(tmp_path: Path, name: str) -> str:
    rel = f"data/videos/{name}.mp4"
    path = tmp_path / "data" / "videos" / f"{name}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return rel


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "p2.db"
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


def test_content_preview_error_http_status_mapping():
    assert ContentPreviewError("not_found", "x").http_status == 404
    assert ContentPreviewError("no_video", "x").http_status == 409
    assert ContentPreviewError("media_unavailable", "x").http_status == 409
    assert ContentPreviewError("article_missing", "x").http_status == 409
    assert ContentPreviewError("unknown_code", "x").http_status == 422


def test_preview_unknown_candidate_returns_404_via_http_status(client):
    resp = client.get("/api/publishing/preview/candidate/no-such")
    assert resp.status_code == 404


def test_job_preview_labels_live_draft_extras(client, tmp_path):
    from src.db.engine import session_scope
    from src.db.models.ingestion import IngestedArticle, IngestionSource
    from src.db.models.publishing import PublishJob, PublisherAccount

    video = _seed_video(tmp_path, "live-extra")
    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-live",
                slug="src-live",
                display_name="Live",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.flush()
        article = IngestedArticle(
            source_id="src-live",
            canonical_url="https://example.com/live",
            title="素材标题",
            generated_video_path=video,
            video_draft_json=json.dumps(
                {"main_line1": "素材库主标题", "summary": "素材摘要"},
                ensure_ascii=False,
            ),
        )
        session.add(article)
        account = PublisherAccount(
            id="acc-dy",
            platform="douyin",
            nickname="dy",
            session_path="data/publish/sessions/dy.json",
            status="active",
        )
        session.add(account)
        session.flush()
        job = PublishJob(
            account_id=account.id,
            video_path=video,
            title="入队标题",
            description="入队描述",
            tags_json="[]",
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
    assert preview["publish"]["title"] == "入队标题"
    assert preview["live_draft_extras"]["main_line1"] == "素材库主标题"
    assert preview["draft_extras_label"] == "当前素材库草稿（非入队快照）"
    assert preview.get("draft_extras") in (None, {})


def test_job_preview_includes_platform_switch_options(client, tmp_path):
    from src.db.engine import session_scope
    from src.db.models.ingestion import IngestedArticle, IngestionSource
    from src.db.models.publishing import PublishJob, PublisherAccount

    video = _seed_video(tmp_path, "multi-plat")
    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-multi",
                slug="src-multi",
                display_name="Multi",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.flush()
        article = IngestedArticle(
            source_id="src-multi",
            canonical_url="https://example.com/multi",
            title="同篇多平台",
            generated_video_path=video,
            video_draft_json=json.dumps({"main_line1": "标题"}, ensure_ascii=False),
        )
        session.add(article)
        acc_dy = PublisherAccount(
            id="acc-m-dy",
            platform="douyin",
            nickname="dy",
            session_path="data/publish/sessions/dy.json",
            status="active",
        )
        acc_ks = PublisherAccount(
            id="acc-m-ks",
            platform="kuaishou",
            nickname="ks",
            session_path="data/publish/sessions/ks.json",
            status="active",
        )
        session.add(acc_dy)
        session.add(acc_ks)
        session.flush()
        job_dy = PublishJob(
            account_id=acc_dy.id,
            video_path=video,
            title="同篇-抖音",
            tags_json="[]",
            source_type="ingestion",
            source_id=article.id,
            status="pending",
        )
        job_ks = PublishJob(
            account_id=acc_ks.id,
            video_path=video,
            title="同篇-快手",
            tags_json="[]",
            source_type="ingestion",
            source_id=article.id,
            status="pending",
        )
        session.add(job_dy)
        session.add(job_ks)
        session.flush()
        job_id = job_dy.id

    resp = client.get(f"/api/publishing/preview/job/{job_id}")
    assert resp.status_code == 200
    options = resp.json()["preview"]["platform_switch_options"]
    platforms = {row["platform"] for row in options}
    assert platforms == {"douyin", "kuaishou"}
    assert all(row.get("job_id") for row in options)
