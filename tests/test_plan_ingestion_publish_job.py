"""TDD for plan_ingestion_publish_job — shared enqueue + preview planning."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from services.publishing.auto_publish import (
    PublishPayloadError,
    create_ingestion_publish_job,
    plan_ingestion_publish_job,
)
from services.publishing.path_guard import PathGuardError
from src.db.engine import init_db, session_scope
from src.db.models.ingestion import IngestedArticle, IngestionSource
from src.db.models.publishing import PublisherAccount


def _seed_video(tmp_path: Path, name: str) -> str:
    rel = f"data/videos/{name}.mp4"
    path = tmp_path / "data" / "videos" / f"{name}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return rel


def _seed_cover(tmp_path: Path, name: str) -> str:
    rel = f"data/publish/covers/{name}.jpg"
    path = tmp_path / "data" / "publish" / "covers" / f"{name}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"cover")
    return rel


def _article(
    tmp_path: Path,
    *,
    platform_draft: dict | None = None,
    cover: str | None = None,
) -> IngestedArticle:
    draft = platform_draft or {
        "main_line1": "行业观察",
        "summary": "摘要",
        "tags": "AI",
        "first_comment": "你怎么看？",
    }
    return IngestedArticle(
        source_id="src-plan",
        canonical_url="https://example.com/plan",
        title="素材标题",
        generated_video_path=_seed_video(tmp_path, "plan-art"),
        generated_cover_path=cover,
        video_draft_json=json.dumps(draft, ensure_ascii=False),
    )


@pytest.fixture
def plan_env(tmp_path, monkeypatch):
    db_path = tmp_path / "plan.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    init_db()
    cover = _seed_cover(tmp_path, "plan-art")
    with session_scope() as session:
        session.add(
            IngestionSource(
                id="src-plan",
                slug="src-plan",
                display_name="Plan",
                adapter_class="aitnt_news",
                enabled=True,
                schedule_cron="0 * * * *",
            )
        )
        session.commit()
    return {"cover": cover}


def test_plan_matches_fields_and_first_comment(plan_env, tmp_path):
    article = _article(tmp_path, cover=plan_env["cover"])
    plan = plan_ingestion_publish_job(article, "kuaishou")

    assert plan.title == "行业观察"
    assert plan.first_comment == "你怎么看？"
    assert plan.compliance.ok is True
    assert plan.video_path.endswith(".mp4")
    assert plan.job_cover_path is not None
    assert plan.preview_cover_path is not None


def test_plan_douyin_clears_job_cover_but_keeps_preview_cover(plan_env, tmp_path):
    article = _article(tmp_path, cover=plan_env["cover"])
    plan = plan_ingestion_publish_job(article, "douyin")

    assert plan.job_cover_path is None
    assert plan.preview_cover_path is not None
    assert any("抖音" in note for note in plan.cover_notes)


def test_plan_reports_compliance_violation_without_raising(plan_env, tmp_path):
    article = _article(
        tmp_path,
        cover=plan_env["cover"],
        platform_draft={
            "main_line1": "这是最佳方案",
            "summary": "摘要",
            "tags": "AI",
        },
    )
    plan = plan_ingestion_publish_job(article, "kuaishou")

    assert plan.compliance.ok is False
    assert plan.violations_payload()
    assert any(v.get("matched") == "最佳" for v in plan.violations_payload())


def test_create_job_raises_when_plan_not_compliant(plan_env, tmp_path):
    article = _article(
        tmp_path,
        cover=plan_env["cover"],
        platform_draft={"main_line1": "这是最佳方案", "summary": "x", "tags": "AI"},
    )
    with session_scope() as session:
        session.add(article)
        session.flush()
        account = PublisherAccount(
            id="acc-plan",
            platform="kuaishou",
            nickname="ks",
            session_path="data/publish/sessions/ks.json",
            status="active",
        )
        session.add(account)
        session.flush()
        with pytest.raises(PublishPayloadError) as exc:
            create_ingestion_publish_job(session, article=article, account=account, scheduled_at=None)
        assert exc.value.reason == "compliance_violation"


def test_plan_invalid_cover_degrades_preview_cover(plan_env, tmp_path):
    article = _article(tmp_path, cover="data/covers/outside.jpg")
    plan = plan_ingestion_publish_job(article, "kuaishou")

    assert plan.job_cover_path is None
    assert plan.preview_cover_path is None
    assert any("封面" in note for note in plan.cover_notes)
