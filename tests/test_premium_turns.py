import json
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.jobs import plan_signature
from services.premium_video.turns import handle_text
from src.db.engine import Base
from src.db.models.premium_video import PremiumVideoJob, PremiumVideoMessage
import src.db.models.premium_video  # noqa: F401


@pytest.fixture(autouse=True)
def _light_video_project_workspace(monkeypatch):
    """Avoid seeding the full bundled video project during unit tests."""

    def _link(workspace: Path, job_id: str) -> None:
        root = workspace / "video-project"
        root.mkdir(parents=True, exist_ok=True)
        (root / "package.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr(
        "services.premium_video.workspace_video.link_job_video_project",
        _link,
    )
    monkeypatch.setattr(
        "services.premium_video.workspace_video.sync_render_props_draft",
        lambda _workspace, _job_id: None,
    )


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()


def _job(session, *, plan=None, materials=None) -> PremiumVideoJob:
    job = PremiumVideoJob(
        entry_article_id="art-entry",
        stage="plan",
        status="active",
        plan_json=json.dumps(plan or {}, ensure_ascii=False),
        materials_json=json.dumps(materials or {}, ensure_ascii=False),
    )
    session.add(job)
    session.flush()
    return job


def _line(text, source="a1"):
    return {
        "id": "l1" if text != "第二句原文" else "l2",
        "text": text,
        "on_camera": False,
        "source_article_id": source,
        "visual": {"type": "card", "text": text, "value": ""},
    }


def test_opening_an_article_happens_only_when_the_director_asks(session):
    job = _job(session, materials={
        "entry_article_id": "art-entry",
        "primary_article_id": "art-entry",
        "articles": [
            {
                "id": "art-entry",
                "loaded": True,
                "text": "入口正文",
                "raw_text": "入口正文",
                "similarity": 1,
                "open_error": "",
            },
            {
                "id": "art-9",
                "loaded": False,
                "text": "",
                "raw_text": "第九篇正文",
                "similarity": 0.2,
                "open_error": "",
            },
        ],
        "images": [],
        "related": [],
    })

    def ignore(workspace: Path):
        assert (workspace / "skills" / "catalog.md").is_file()
        playbook = workspace / "skills" / "channels_playbook.md"
        assert playbook.is_file()
        assert "share_line" in playbook.read_text(encoding="utf-8")

    handle_text(session, job, "打开文章 art-9", runner=ignore)
    assert json.loads(job.materials_json)["articles"][1]["loaded"] is False

    def ask(workspace: Path):
        (workspace / "drafts" / "actions.json").write_text(
            json.dumps({"actions": [{"skill": "open_article", "article_id": "art-9"}]}, ensure_ascii=False),
            encoding="utf-8",
        )

    message = handle_text(session, job, "把第九篇也用上", runner=ask)
    loaded = next(row for row in json.loads(job.materials_json)["articles"] if row["id"] == "art-9")
    assert loaded["loaded"] is True
    assert "已装入文章" in message.body


def test_path_escape_discards_plan(session):
    original = "第二句原文"
    plan = {
        "profile_id": "",
        "lines": [
            _line("第一句"),
            _line(original),
        ],
    }
    job = _job(session, plan=plan, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "第一句第二句原文"}],
        "images": [],
    })
    outside = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "cmd.exe"
    escaped = {
        "profile_id": "",
        "lines": [
            _line("第一句"),
            {
                **_line(original),
                "text": "改短了",
                "visual": {"type": "image", "image_id": "img-1", "path": str(outside)},
            },
        ],
    }

    def runner(workspace: Path):
        (workspace / "drafts").mkdir(parents=True, exist_ok=True)
        (workspace / "drafts" / "plan.json").write_text(json.dumps(escaped, ensure_ascii=False), encoding="utf-8")
        (workspace / "session.jsonl").write_text(
            json.dumps({"type": "tool/call", "arguments": {"path": str(outside)}}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    message = handle_text(session, job, "把第二句改短", runner=runner)
    assert "计划里写了工作区外的路径" in message.body
    assert json.loads(job.plan_json)["lines"][1]["text"] == original


def test_old_turn_paths_do_not_discard_this_turn(session):
    plan = {
        "profile_id": "",
        "lines": [_line("第一句")],
    }
    job = _job(session, plan=plan, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "第一句"}],
        "images": [],
    })
    outside = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "cmd.exe"

    def runner(workspace: Path):
        (workspace / "drafts").mkdir(parents=True, exist_ok=True)
        (workspace / "drafts" / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        (workspace / "drafts" / "reply.txt").write_text("好，继续。", encoding="utf-8")
        (workspace / "session.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {"type": "tool/call", "data": {"turn": 1, "arguments": {"path": str(outside)}}},
                        ensure_ascii=False,
                    ),
                    json.dumps(
                        {"type": "tool/call", "data": {"turn": 2, "arguments": {"command": "Get-Content drafts/reply.txt"}}},
                        ensure_ascii=False,
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    message = handle_text(session, job, "继续", runner=runner)
    assert "工作区外" not in message.body
    assert "好，继续。" in message.body


def test_excluding_related_rejects_numbers_only_found_there(session):
    plan = {"profile_id": "", "lines": [_line("没有数字")]}
    job = _job(session, plan=plan, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "没有数字"}],
        "images": [],
        "related": [{"story_id": "s2", "loaded": True, "text": "订单储备约500亿美元", "title": "相关"}],
        "related_excluded": False,
    })
    def exclude(workspace: Path):
        (workspace / "drafts" / "actions.json").write_text(
            json.dumps({"actions": [{"skill": "exclude_related"}]}, ensure_ascii=False),
            encoding="utf-8",
        )

    handle_text(session, job, "相关主题里的数字不要用", runner=exclude)
    bad = {"profile_id": "", "lines": [_line("储备500亿美元")]}

    def runner(workspace: Path):
        (workspace / "drafts").mkdir(parents=True, exist_ok=True)
        (workspace / "drafts" / "plan.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")

    message = handle_text(session, job, "写上相关稿里的数字", runner=runner)
    assert json.loads(job.plan_json)["lines"][0]["text"] == "没有数字"
    assert "500" in message.body


def test_agree_word_is_not_a_fixed_command(session):
    called = []
    text = "开场白足够做一句"
    job = _job(session, plan={"profile_id": "", "lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    handle_text(session, job, "同意", runner=lambda _ws: called.append(1))
    assert called == [1]
    assert job.stage == "plan"


def test_plan_unchanged_without_reply_does_not_surface_plan_noise(session):
    text = "一句"
    job = _job(
        session,
        plan={"profile_id": "", "lines": [_line(text)]},
        materials={"articles": [{"id": "a1", "loaded": True, "text": text}], "images": []},
    )

    def runner(workspace: Path):
        (workspace / "drafts" / "actions.json").write_text('{"actions": []}', encoding="utf-8")

    message = handle_text(session, job, "你好", runner=runner)
    assert message.body == ""


def test_director_reply_falls_back_to_nested_session_log(session):
    job = _job(session, plan={"profile_id": "", "lines": [_line("一句")]})
    assistant_line = "你好，我是导演，想先聊选题还是直接改一版计划？"

    def runner(workspace: Path):
        log = workspace / "session" / "session.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "type": "assistant/message",
            "data": {"message": {"content": [{"type": "text", "text": assistant_line}]}},
        }
        log.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
        (workspace / "drafts" / "actions.json").write_text('{"actions": []}', encoding="utf-8")

    message = handle_text(session, job, "你好", runner=runner)
    assert assistant_line in message.body
    assert "这一轮没有改计划" not in message.body


def test_conversational_question_gets_a_reply_not_plan_noise(session):
    job = _job(session, plan={"profile_id": "", "lines": [_line("一句")]})
    reply_text = "我可以帮你打开文章、选配图、写计划、配音和出片。你想先聊哪一步？"

    def runner(workspace: Path):
        (workspace / "drafts" / "reply.txt").write_text(reply_text, encoding="utf-8")
        (workspace / "drafts" / "actions.json").write_text('{"actions": []}', encoding="utf-8")

    message = handle_text(session, job, "你都有什么技能？", runner=runner)
    assert reply_text in message.body
    assert "这一轮没有改计划" not in message.body
    card = json.loads(message.card_json or "{}")
    assert "calls" not in card


def test_director_can_start_the_cut_without_rewriting_the_plan(session):
    called = []
    text = "开场白足够做一句"
    plan = {"profile_id": "", "lines": [_line(text)]}
    job = _job(session, plan=plan, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    job.stage = "render"
    job.timeline_json = json.dumps({
        "plan_sig": plan_signature(plan),
        "lines": [{"id": "l1", "duration": 91, "audio_path": "/a.wav"}],
    })

    def runner(workspace: Path):
        called.append((workspace / "turn.txt").read_text(encoding="utf-8"))
        (workspace / "drafts" / "actions.json").write_text(
            json.dumps({"actions": [{"skill": "render"}]}, ensure_ascii=False),
            encoding="utf-8",
        )

    def produce(_session, current, actions):
        assert actions[0]["skill"] == "render"
        current.stage = "render"
        current.video_path = "out.mp4"
        return ["已按当前配音出片"]

    message = handle_text(session, job, "开始出片", runner=runner, produce=produce)
    assert called and "开始出片" in called[0]
    assert "当前阶段：成片" in called[0]
    assert "改计划" not in message.body
    assert "已按当前配音出片" in message.body
    assert job.stage == "render"
    cards = [
        json.loads(row.card_json or "{}")
        for row in session.query(PremiumVideoMessage).filter_by(job_id=job.id, role="agent")
    ]
    calls = next(card["calls"] for card in cards if card.get("calls"))
    assert calls == [{
        "skill": "render",
        "label": "出片",
        "state": "done",
        "detail": "已按当前配音出片",
    }]


def test_bom_plan_is_accepted(session):
    text = "没有数字"
    job = _job(session, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    plan = {"profile_id": "", "lines": [_line(text)]}

    def runner(workspace: Path):
        raw = json.dumps(plan, ensure_ascii=False).encode("utf-8")
        (workspace / "drafts" / "plan.json").write_bytes(b"\xef\xbb\xbf" + raw)

    message = handle_text(session, job, "写一版计划", runner=runner)
    assert json.loads(job.plan_json)["lines"][0]["text"] == text
    assert "计划已更新" in message.body


def test_rejected_plan_stays_visible(session):
    job = _job(session, plan={"profile_id": "", "lines": [_line("原句")]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "原句开场"}],
        "images": [],
    })
    draft = {
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "开场",
            "on_camera": True,
            "source_article_id": "a1",
            "visual": {"type": "avatar"},
        }],
    }

    def runner(workspace: Path):
        (workspace / "drafts" / "plan.json").write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")

    message = handle_text(session, job, "写出镜", runner=runner)
    assert json.loads(job.plan_json)["lines"][0]["text"] == "原句"
    card = json.loads(message.card_json)
    assert card["accepted"] is False
    assert card["plan"]["lines"][0]["text"] == "开场"
    assert "试听已通过" in message.body


def test_selected_passed_profile_adopts_the_visible_draft(session):
    from services.premium_video.profiles import save_profile
    from services.premium_video.turns import select_profile
    from src.db.models.premium_video import PremiumVideoMessage

    profile = save_profile(session, {
        "name": "主播",
        "avatar_kind": "video",
        "avatar_path": "/data/a.mp4",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "musetalk",
    })
    profile.test_status = "passed"
    job = _job(session, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "开场白"}],
        "images": [],
    })
    draft = {
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "开场白",
            "on_camera": True,
            "source_article_id": "a1",
            "visual": {"type": "avatar"},
        }],
    }
    session.add(PremiumVideoMessage(
        job_id=job.id,
        role="agent",
        body="这一版没有采纳",
        card_json=json.dumps({"plan": draft, "accepted": False}, ensure_ascii=False),
    ))
    session.flush()
    message = select_profile(session, job, profile.id)
    assert json.loads(job.plan_json)["profile_id"] == profile.id
    assert "可以继续" in message.body
    assert json.loads(message.card_json)["accepted"] is True

    with pytest.raises(ValueError, match="试听已通过"):
        select_profile(session, job, "missing")


def test_voice_only_profile_is_kept_for_off_camera_lines(session):
    from services.premium_video.profiles import save_profile
    from services.premium_video.turns import select_profile
    from src.db.models.premium_video import PremiumVideoMessage

    profile = save_profile(session, {
        "name": "晓晓",
        "avatar_kind": "none",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-XiaoxiaoNeural",
        "engine": "voice",
    })
    profile.test_status = "passed"
    job = _job(session, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "开场白"}],
        "images": [],
    })
    draft = {
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "开场白",
            "on_camera": False,
            "source_article_id": "a1",
            "visual": {"type": "card", "text": "开场白", "value": ""},
        }],
    }
    session.add(PremiumVideoMessage(
        job_id=job.id,
        role="agent",
        body="计划",
        card_json=json.dumps({"plan": draft, "accepted": False}, ensure_ascii=False),
    ))
    session.flush()
    message = select_profile(session, job, profile.id)
    assert json.loads(job.plan_json)["profile_id"] == profile.id
    assert "配音方案" in message.body
    assert json.loads(message.card_json)["accepted"] is True


def test_described_images_are_written_first(session):
    job = _job(session, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "没有数字"}],
        "images": [
            {"id": "blank", "article_id": "a1", "score": None, "description": ""},
            {"id": "chart", "article_id": "a1", "score": 49, "description": "折线图"},
        ],
    })
    seen = {}

    def runner(workspace: Path):
        seen["images"] = json.loads((workspace / "material" / "images" / "index.json").read_text(encoding="utf-8"))
        plan = {"profile_id": "", "lines": [_line("没有数字")]}
        (workspace / "drafts" / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    handle_text(session, job, "写一版计划", runner=runner)
    assert [row["id"] for row in seen["images"]] == ["chart", "blank"]


def test_agree_file_advances_out_of_plan(session, monkeypatch):
    from services.premium_video.turns import handle_text

    text = "开场白足够做一句"
    job = _job(session, plan={"profile_id": "", "lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    job.mode = "execute"
    monkeypatch.setattr("services.premium_video.advance.advance_after_agree", lambda db, current, previous: "已进入配音")

    def runner(workspace):
        (workspace / "drafts" / "agree.json").write_text('{"agree": true}', encoding="utf-8")

    message = handle_text(session, job, "同意这一版", runner=runner, produce=lambda *args: ["不应配音两次"])
    assert job.stage == "narration"
    assert "不应配音两次" not in (message.body or "")
    assert "已进入配音" in message.body


def test_agree_file_advances_even_if_an_old_plan_mode_is_stored(session, monkeypatch):
    from services.premium_video.turns import handle_text

    text = "开场白足够做一句"
    job = _job(session, plan={"profile_id": "", "lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    job.mode = "plan"
    monkeypatch.setattr("services.premium_video.advance.advance_after_agree", lambda db, current, previous: "已进入配音")

    def runner(workspace):
        (workspace / "drafts" / "agree.json").write_text('{"agree": true}', encoding="utf-8")

    message = handle_text(session, job, "同意这一版", runner=runner)
    assert job.stage == "narration"
    assert "计划模式不能同意" not in (message.body or "")
    assert "已进入配音" in message.body


def test_missing_dsh_leaves_the_plan(session):
    from services.premium_video.dsh_runner import DshUnavailable
    from services.premium_video.turns import handle_text

    job = _job(session, plan={"lines": []})

    def runner(_workspace):
        raise DshUnavailable()

    message = handle_text(session, job, "写一版", runner=runner)
    assert message.body == "未检测到 dsh"
    assert job.plan_json == '{"lines": []}'


def test_prompt_source_has_no_render_commands():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
    for name in ("motion_markup.md", "caption_pages.md", "docs_lookup.md"):
        assert name in source
        assert (Path("services/premium_video/skills") / name).is_file()


def test_image_attached_during_the_turn_is_in_the_pack(session):
    text = "一句口播没有数字"
    job = _job(session, plan={"lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    other_factory = sessionmaker(bind=session.get_bind())

    def runner(workspace):
        other = other_factory()
        try:
            current = other.get(PremiumVideoJob, job.id)
            pack = json.loads(current.materials_json)
            pack["images"] = [{"id": "img-new", "description": "百元美钞"}]
            current.materials_json = json.dumps(pack, ensure_ascii=False)
            other.commit()
        finally:
            other.close()
        plan = {
            "lines": [{
                "id": "l1",
                "text": text,
                "on_camera": False,
                "source_article_id": "a1",
                "visual": {"type": "image", "image_id": "img-new", "reason": "画面是百元美钞"},
            }]
        }
        (workspace / "drafts" / "plan.json").write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

    message = handle_text(session, job, "去素材库找图", runner=runner)
    assert "不在素材包里" not in (message.body or "")
    assert "计划已更新" in (message.body or "")
    saved = json.loads(job.plan_json)
    assert saved["lines"][0]["visual"]["image_id"] == "img-new"
