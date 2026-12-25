import json
from types import SimpleNamespace

from services.premium_video.plan_readiness import narrate_block_reason, render_block_reason
from services.premium_video.tool_gate import block_reason
from services.premium_video.turns import _compose_agent_body, _polish_skill_notes


def test_narrate_blocked_without_lines():
    assert narrate_block_reason({"lines": []}).startswith("还没有口播")
    assert block_reason(SimpleNamespace(plan_json="{}", timeline_json="{}"), "narrate")


def test_render_blocked_zero_timeline():
    job = SimpleNamespace(
        plan_json='{"lines": [{"id": "l1", "text": "你好"}]}',
        timeline_json='{"lines": [{"duration": 0}], "plan_sig": "x"}',
    )
    reason = render_block_reason(job, {"lines": [{"id": "l1", "text": "你好"}]})
    assert reason


def test_digital_render_waits_for_target_duration():
    from services.premium_video.jobs import plan_signature

    plan = {
        "production_mode": "digital_human_news",
        "lines": [{"id": "l1", "text": "你好", "on_camera": False}],
    }
    job = SimpleNamespace(
        plan_json='{"production_mode":"digital_human_news"}',
        timeline_json='{}',
    )
    job.plan_json = json.dumps(plan)
    job.timeline_json = json.dumps({
        "lines": [{"id": "l1", "duration": 20, "audio_path": "voice.mp3"}],
        "plan_sig": plan_signature(plan),
    })

    reason = render_block_reason(job, plan)

    assert "35 到 55 秒" in reason


def test_avatar_is_not_ready_when_the_generated_video_file_is_missing(tmp_path):
    from services.premium_video.skills import _avatar_ready

    job = SimpleNamespace(timeline_json=json.dumps({
        "lines": [{"id": "l1", "avatar_path": str(tmp_path / "gone.mp4")}],
    }))
    plan = {"lines": [{"id": "l1", "on_camera": True}]}

    assert _avatar_ready(job, plan) is False


def test_agent_render_generates_the_full_avatar_before_digital_news_render(monkeypatch, tmp_path):
    from services.premium_video.jobs import narration_input_signature
    from services.premium_video.skills import run_production

    plan = {"production_mode": "digital_human_news", "lines": [{"id": "l1", "text": "开场"}]}
    timeline = {"lines": [{"id": "l1", "duration": 42}], "narration_sig": narration_input_signature(plan)}
    job = SimpleNamespace(
        plan_json=json.dumps(plan), timeline_json=json.dumps(timeline),
        stage="narration", video_path="", error="",
    )
    path, audio = (tmp_path / name for name in ("host.mp4", "narration.wav"))
    path.touch()
    audio.touch()
    calls = []

    def call(module, _function, _session, current):
        calls.append(module)
        if module == "avatar":
            timeline["avatar"] = {
                "path": str(path), "audio_path": str(audio), "narration_seconds": 42, "video_seconds": 42.2,
            }
            current.timeline_json = json.dumps(timeline)
        else:
            current.video_path = "finish.mp4"

    monkeypatch.setattr("services.premium_video.skills._call", call)

    assert run_production(None, job, [{"skill": "render"}]) == ["已按当前配音出片。成片文件：finish.mp4"]
    assert calls == ["avatar", "qa"]


def test_digital_news_can_retry_an_interrupted_avatar_stage(monkeypatch):
    from services.premium_video.advance import advance_after_agree

    job = SimpleNamespace(
        plan_json='{"production_mode":"digital_human_news"}', stage="avatar", error="",
    )
    calls = []

    def load(name):
        assert name == "avatar"
        return SimpleNamespace(apply_avatar=lambda _session, current: calls.append(current))

    monkeypatch.setattr("services.premium_video.advance._load_optional", load)

    assert advance_after_agree(None, job, "avatar") == ""
    assert calls == [job]


def test_compose_drops_fake_success_on_failure():
    plan_note = "这一版没有采纳：第 10 句的小动画类型不对"
    notes = [
        "技能没有完成：计划里没有这句口播。",
        "配音已生成，一共 0 秒。",
        "已按当前配音出片。成片文件：/tmp/x.mp4",
    ]
    polished = _polish_skill_notes(plan_note, notes)
    assert not any(n.startswith("已按当前配音出片") for n in polished)
    body = _compose_agent_body("", plan_note, notes)
    assert "0 秒" not in body or "技能没有完成" in body
    assert "不会配音或出片" in body
