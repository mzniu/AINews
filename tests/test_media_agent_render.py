import json

from src.db.models.ingestion import MediaGenerationJob
from tests.media_agent_fakes import make_article, memory_session


def test_render_enqueues_once_and_records_bypass():
    from services.media_agent.render import enqueue_work_render, render_action
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(
        session,
        video_draft_json=json.dumps({"main_line1": "增长 10 倍", "summary": "口播"}, ensure_ascii=False),
        content_text="没有这个数字",
    )
    work, _created = open_for_article(session, article.id)
    action = render_action(session, work)
    assert action["label"] == "仍要出片（自动选图）"
    assert "开始后会新增一条出片任务" in action["summary"]
    assert action["confirm"] is False
    first = enqueue_work_render(session, work)
    assert first["enqueued"] is True
    job = session.get(MediaGenerationJob, first["job_id"])
    assert job.trigger_reason == "media_agent"
    stored = json.loads(job.payload_json)
    config = stored["pipeline_config"]
    assert config["generate_content"] is False
    assert config["reuse_selected_images"] is False
    assert config["skip_if_done"] is False
    assert work.fact_gate_bypassed is True
    second = enqueue_work_render(session, work)
    assert second["enqueued"] is False
    assert json.loads(session.get(MediaGenerationJob, first["job_id"]).payload_json) == stored


def test_user_images_and_plan_mode_and_publish_link():
    from services.media_agent.drafts import note_user_edit
    from services.media_agent.render import enqueue_work_render, render_action
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(
        session,
        video_draft_json=json.dumps({"main_line1": "标题"}, ensure_ascii=False),
        content_text="标题",
    )
    work, _created = open_for_article(session, article.id)
    work.image_selection = "user"
    work.cover_image_path = "covers/picked.png"
    action = render_action(session, work)
    assert action["label"] == "同意并出片"
    assert action["publish_href"] == ""
    queued = enqueue_work_render(session, work)
    payload = json.loads(session.get(MediaGenerationJob, queued["job_id"]).payload_json)
    assert payload["pipeline_config"]["reuse_selected_images"] is True
    assert payload["pipeline_config"]["cover_image_path"] == "covers/picked.png"
    assert payload["final_grade"] == "C"
    assert payload["final_total"] == 0
    note_user_edit(work)
    running = render_action(session, work)
    assert running["enabled"] is False
    assert "当前成片完成后可再用新稿出一条" in running["reason"]

    work.mode = "plan"
    work.media_job_id = None
    work.status = "ready"
    planned = render_action(session, work)
    assert planned["enabled"] is False
    assert planned["reason"] == "切换到执行后才能出片"

    work.mode = "execute"
    work.media_job_id = queued["job_id"]
    job = session.get(MediaGenerationJob, queued["job_id"])
    job.status = "succeeded"
    article.generated_video_path = "cut.mp4"
    done = render_action(session, work)
    assert done["publish_href"] == "/publish-queue"
