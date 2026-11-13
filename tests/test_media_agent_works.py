from datetime import datetime

from src.db.models.ingestion import MediaGenerationJob
from tests.media_agent_fakes import make_article, memory_session


def test_one_work_per_article_and_status_ignores_old_video():
    from services.media_agent.works import STATUS_LABELS, open_for_article

    session = memory_session()
    article = make_article(session, generated_video_path="old.mp4", video_draft_json='{"main_line1":"标题"}')
    first, created = open_for_article(session, article.id)
    again, created_again = open_for_article(session, article.id)
    assert created is True
    assert created_again is False
    assert again.id == first.id
    assert again.status == "ready"
    assert STATUS_LABELS["ready"] == "待出片"


def test_status_follows_job():
    from services.media_agent.works import create_work, list_works, open_for_article, refresh_status

    session = memory_session()
    article = make_article(session, generated_video_path="cut.mp4", video_draft_json='{"main_line1":"标题"}')
    work, _created = open_for_article(session, article.id)
    job = MediaGenerationJob(article_id=article.id, status="pending", trigger_reason="media_agent")
    session.add(job)
    session.flush()
    work.media_job_id = job.id
    assert refresh_status(session, work) == "rendering"
    job.status = "succeeded"
    assert refresh_status(session, work) == "rendered"
    job.status = "failed"
    assert refresh_status(session, work) == "failed"
    blank = create_work(session)
    assert blank.status == "picking"
    older = create_work(session)
    older.updated_at = datetime(2020, 1, 1)
    blank.updated_at = datetime(2024, 1, 1)
    session.flush()
    unbound = [row.id for row in list_works(session) if row.article_id is None]
    assert unbound[0] == blank.id


def test_bind_does_not_move_an_already_bound_work():
    from services.media_agent.works import bind_article, create_work
    from src.db.models.media_agent import MediaAgentMessage

    session = memory_session()
    first = make_article(session, canonical_url="https://example.com/1", title="甲")
    second = make_article(session, canonical_url="https://example.com/2", title="乙")
    work = create_work(session)
    bound = bind_article(session, work, first.id)
    other = bind_article(session, bound, second.id)
    assert bound.article_id == first.id
    assert other.id != bound.id
    assert other.article_id == second.id
    messages = session.query(MediaAgentMessage).filter_by(work_id=bound.id).all()
    assert any("已选定《甲》" in row.body for row in messages)


def test_bind_unbound_work_opens_existing_article_work():
    from services.media_agent.works import bind_article, create_work, open_for_article

    session = memory_session()
    article = make_article(session, title="甲")
    existing, _created = open_for_article(session, article.id)
    blank = create_work(session)
    opened = bind_article(session, blank, article.id)
    assert opened.id == existing.id
    assert blank.article_id is None
