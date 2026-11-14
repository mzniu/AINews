import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.jobs import (
    agree,
    invalidate_all_audio,
    invalidate_line,
    list_finished,
    narration_total_sec,
    open_or_create,
)
from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource, Story, StoryArticle
from src.db.models.premium_video import PremiumVideoJob
import src.db.models.knowledge_graph  # noqa: F401
import src.db.models.premium_video  # noqa: F401


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()


def _job(session) -> PremiumVideoJob:
    source = IngestionSource(id="src", slug="src", display_name="src", adapter_class="test")
    session.add(source)
    session.flush()
    article = IngestedArticle(
        source_id="src",
        canonical_url="https://a",
        title="稿",
        content_text="开场白足够做一句",
        media_pipeline_status="idle",
    )
    session.add(article)
    session.flush()
    job = PremiumVideoJob(
        entry_article_id=article.id,
        stage="narration",
        status="active",
        plan_json=json.dumps({
            "profile_id": "",
            "lines": [{
                "id": "l1",
                "text": "开场白足够做一句",
                "on_camera": False,
                "source_article_id": article.id,
                "visual": {"type": "card", "text": "开场白足够做一句", "value": ""},
            }],
        }, ensure_ascii=False),
        materials_json=json.dumps({
            "articles": [{"id": article.id, "loaded": True, "text": "开场白足够做一句"}],
            "images": [],
        }),
        timeline_json=json.dumps({
            "lines": [
                {"id": "l1", "duration": 10, "audio_path": "/l1.wav"},
                {"id": "l2", "duration": 10, "audio_path": "/l2.wav"},
                {"id": "l3", "duration": 10, "audio_path": "/l3.wav", "avatar_path": "/a.mp4"},
            ]
        }),
    )
    session.add(job)
    session.flush()
    return job


def test_duration_gate_blocks_avatar_stage(session):
    assert narration_total_sec([10, 10]) == 20.2
    job = _job(session)
    job.timeline_json = json.dumps({
        "lines": [
            {"id": "l1", "duration": 10, "audio_path": "/l1.wav"},
            {"id": "l2", "duration": 10, "audio_path": "/l2.wav"},
        ]
    })
    agree(session, job)
    assert job.stage == "narration"


def test_edit_line_drops_only_that_line(session):
    job = _job(session)
    invalidate_line(job, "l3")
    timeline = json.loads(job.timeline_json)
    assert timeline["lines"][0]["audio_path"] == "/l1.wav"
    assert timeline["lines"][2]["audio_path"] == ""
    assert timeline["lines"][2]["avatar_path"] == ""


def test_qualified_narration_without_camera_goes_to_render(session):
    assert narration_total_sec([30]) == 30
    job = _job(session)
    job.timeline_json = json.dumps({"lines": [{"id": "l1", "duration": 30, "audio_path": "/l1.wav"}]})
    agree(session, job)
    assert job.stage == "render"


def test_profile_change_clears_audio(session):
    job = _job(session)
    invalidate_all_audio(job)
    timeline = json.loads(job.timeline_json)
    assert all(line["audio_path"] == "" for line in timeline["lines"])
    assert all(line.get("avatar_path", "") == "" for line in timeline["lines"])


def _source(session) -> IngestionSource:
    source = IngestionSource(id="src-story", slug="src-story", display_name="src", adapter_class="test")
    session.add(source)
    session.flush()
    return source


def test_second_click_returns_active_job(session):
    source = _source(session)
    story = Story(canonical_title="同题")
    session.add(story)
    session.flush()
    article = IngestedArticle(
        source_id=source.id,
        canonical_url="https://story",
        title="同题稿",
        content_text="正文",
        story_id=story.id,
        media_pipeline_status="succeeded",
    )
    session.add(article)
    session.flush()
    session.add(StoryArticle(story_id=story.id, article_id=article.id, similarity_score=1))
    session.flush()
    first = open_or_create(session, article.id)
    second = open_or_create(session, article.id)
    assert first.id == second.id
    session.refresh(article)
    assert article.media_pipeline_status == "succeeded"


def test_ready_job_does_not_block_a_new_one(session):
    source = _source(session)
    story = Story(canonical_title="再来")
    session.add(story)
    session.flush()
    article = IngestedArticle(
        source_id=source.id,
        canonical_url="https://again",
        title="再来",
        content_text="正文",
        story_id=story.id,
    )
    session.add(article)
    session.flush()
    session.add(StoryArticle(story_id=story.id, article_id=article.id, similarity_score=1))
    session.flush()
    job = open_or_create(session, article.id)
    job.status = "ready"
    session.flush()
    nxt = open_or_create(session, article.id)
    assert nxt.id != job.id
    assert [row.id for row in list_finished(session, story.id)] == [job.id]


def test_agent_work_list_uses_entry_title_and_status_label(session):
    from services.premium_video.jobs import list_agent_works, open_or_create

    source = IngestionSource(id="list-src", slug="list-src", display_name="src", adapter_class="test")
    session.add(source)
    session.flush()
    article = IngestedArticle(
        source_id="list-src",
        canonical_url="https://list.example/a",
        title="入口稿标题",
        content_text="正文没有数字",
        generated_video_path="",
        media_pipeline_status="idle",
    )
    session.add(article)
    session.flush()
    job = open_or_create(session, article.id)
    session.commit()
    rows = list_agent_works(session)
    assert rows[0]["id"] == job.id
    assert rows[0]["title"] == "入口稿标题"
    assert rows[0]["status_label"] == "制作中"
    assert rows[0]["stage_label"] == "计划"
    assert rows[0]["mode"] == "execute"
    assert article.generated_video_path == ""
    assert article.media_pipeline_status == "idle"


def test_save_plan_rejects_a_number_missing_from_the_article(session):
    from services.premium_video.jobs import open_or_create, save_plan

    source = IngestionSource(id="plan-src", slug="plan-src", display_name="src", adapter_class="test")
    session.add(source)
    session.flush()
    article = IngestedArticle(
        source_id="plan-src",
        canonical_url="https://plan.example/a",
        title="计划稿",
        content_text="订单储备约500亿美元",
    )
    session.add(article)
    session.flush()
    job = open_or_create(session, article.id)
    original = job.plan_json
    errors = save_plan(session, job, [{
        "id": "l1",
        "text": "订单储备约900亿美元",
        "on_camera": False,
        "source_article_id": article.id,
        "visual": {"type": "card", "text": "订单约900亿美元", "value": "900亿"},
    }], "")
    assert errors
    assert job.plan_json == original

    saved = save_plan(session, job, [{
        "id": "l1",
        "text": "订单储备约500亿美元",
        "on_camera": False,
        "source_article_id": article.id,
        "visual": {"type": "card", "text": "订单约500亿美元", "value": "500亿"},
    }], "")
    assert saved == []
    assert "500亿" in job.plan_json
