import json

from src.db.models.ingestion import MediaGenerationJob
from src.db.models.media_agent import MediaAgentMessage
from tests.media_agent_fakes import make_article, memory_session


def test_turn_gives_the_model_the_user_text():
    from services.media_agent.runner import run_turn
    from services.media_agent.works import create_work

    session = memory_session()
    work = create_work(session)
    seen = {}

    def complete(messages):
        seen["messages"] = messages
        return json.dumps({"say": "开始写文案", "plan": [], "tool": {"name": "draft_copy", "arguments": {}}})

    run_turn(session, work, "按这篇写文案", complete=complete, tools={"draft_copy": lambda **kwargs: {"detail": "已写文案"}})
    blob = json.dumps(seen["messages"], ensure_ascii=False)
    assert "按这篇写文案" in blob
    assert "draft_copy" in blob
    assert session.query(MediaAgentMessage).filter_by(role="user").one().body == "按这篇写文案"


def test_plan_mode_stores_plan_and_ignores_tools():
    from services.media_agent.runner import run_turn
    from services.media_agent.works import create_work

    session = memory_session()
    work = create_work(session)
    work.mode = "plan"

    def complete(_messages):
        return json.dumps(
            {"say": "先看计划", "plan": ["找稿", "写文案", "出片"], "tool": {"name": "search_articles", "arguments": {"q": "x"}}}
        )

    called = {}
    run_turn(
        session,
        work,
        "做一条",
        complete=complete,
        tools={"search_articles": lambda **kwargs: called.setdefault("hit", True)},
    )
    assert json.loads(work.plan_json) == ["找稿", "写文案", "出片"]
    assert called == {}


def test_tool_retries_once_then_stops():
    from services.media_agent.runner import run_turn
    from services.media_agent.works import create_work

    session = memory_session()
    work = create_work(session)
    called = {}

    def complete(_messages):
        return json.dumps({"say": "", "plan": [], "tool": {"name": "search_articles", "arguments": {}}})

    def tool(**kwargs):
        called["n"] = called.get("n", 0) + 1
        if called["n"] >= 3:
            called["extra"] = True
        raise RuntimeError("暂时失败")

    run_turn(session, work, "找", complete=complete, tools={"search_articles": tool})
    cards = [json.loads(row.card_json) for row in session.query(MediaAgentMessage).all() if row.card_json]
    assert any(card.get("state") == "error" for card in cards)
    assert called.get("extra") is not True
    assert called["n"] == 2


def test_start_video_waits_for_confirm():
    from services.media_agent.runner import run_turn
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({"main_line1": "标题"}, ensure_ascii=False), content_text="标题")
    work, _created = open_for_article(session, article.id)

    def complete(_messages):
        return json.dumps({"say": "", "plan": [], "tool": {"name": "start_video", "arguments": {}}})

    run_turn(session, work, "出片吧", complete=complete, tools={})
    assert session.query(MediaGenerationJob).count() == 0
    last = session.query(MediaAgentMessage).filter_by(role="agent").order_by(MediaAgentMessage.created_at.desc()).first()
    assert "开始后会新增一条出片任务" in last.body
    assert json.loads(last.card_json)["awaiting_render_confirm"] is True

    def should_not_run(_messages):
        raise AssertionError("complete called")

    run_turn(session, work, "确认", complete=should_not_run, tools={})
    job = session.query(MediaGenerationJob).one()
    assert job.trigger_reason == "media_agent"


def test_unknown_tool_does_not_run():
    from services.media_agent.runner import run_turn
    from services.media_agent.works import create_work

    session = memory_session()
    work = create_work(session)
    called = {}

    def complete(_messages):
        return json.dumps({"say": "", "plan": [], "tool": {"name": "shell", "arguments": {}}})

    run_turn(session, work, "跑", complete=complete, tools={"shell": lambda **kwargs: called.setdefault("hit", True)})
    body = session.query(MediaAgentMessage).filter_by(role="agent").one().body
    assert body.startswith("我只能做这几件事")
    assert called == {}


def test_draft_copy_asks_before_overwriting_edits():
    from services.media_agent.drafts import mark_edited
    from services.media_agent.runner import run_turn
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({"main_line1": "手改"}, ensure_ascii=False))
    work, _created = open_for_article(session, article.id)
    mark_edited(session, work, "main_line1")
    called = {}

    def complete(_messages):
        return json.dumps({"say": "", "plan": [], "tool": {"name": "draft_copy", "arguments": {"fields": ["main_line1"]}}})

    run_turn(session, work, "标题再狠一点", complete=complete, tools={"draft_copy": lambda **kwargs: called.setdefault("hit", True)})
    assert json.loads(article.video_draft_json)["main_line1"] == "手改"
    assert called == {}
    assert "是否覆盖" in session.query(MediaAgentMessage).filter_by(role="agent").one().body
