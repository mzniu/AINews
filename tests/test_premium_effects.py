import json
from types import SimpleNamespace

from services.premium_video.render_props import build_narrated_cut_props
from services.premium_video.skills import apply_effect_actions


def _job(plan):
    return SimpleNamespace(plan_json=json.dumps(plan, ensure_ascii=False))


def test_effect_skills_write_plan_fields_without_touching_spoken_text():
    job = _job({
        "lines": [
            {"id": "l1", "text": "开场", "visual": {"type": "image", "image_id": "i1"}},
            {"id": "l2", "text": "74.8%", "visual": {"type": "card", "text": "准确率", "value": "74.8%"}},
        ],
    })
    notes = apply_effect_actions(job, [
        {"skill": "set_transition", "style": "fade"},
        {"skill": "set_look", "style": "vignette", "line_id": "l1"},
        {"skill": "pop_number", "line_id": "l2"},
        {"skill": "set_captions", "mode": "words"},
        {"skill": "set_template", "template_id": "flash_news_violet"},
    ])
    plan = json.loads(job.plan_json)
    assert plan["lines"][0]["text"] == "开场"
    assert plan["lines"][0]["visual"]["transition_in"] == "fade"
    assert plan["lines"][0]["visual"]["look"] == "vignette"
    assert plan["lines"][1]["visual"]["number_pop"] is True
    assert plan["lines"][1]["visual"].get("look") is None
    assert plan["captions"] == "words"
    assert plan["template_id"] == "flash_news_violet"
    assert any("紫夜" in note for note in notes)


def test_unknown_transition_is_rejected():
    job = _job({"lines": [{"id": "l1", "text": "一句", "visual": {"type": "image"}}]})
    notes = apply_effect_actions(job, [{"skill": "set_transition", "style": "spin"}])
    assert notes == ["转场只能是 fade、slide、wipe 或 none"]
    assert "spin" not in job.plan_json


def test_render_props_carry_effects_and_words():
    job = SimpleNamespace(
        plan_json=json.dumps({
            "captions": "words",
            "caption_plate": "bar",
            "lines": [{
                "id": "l1",
                "text": "开场",
                "visual": {"type": "image", "image_id": "i1", "transition_in": "slide", "look": "glow", "shine": True},
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({
            "lines": [{
                "id": "l1",
                "duration": 3,
                "audio_path": "/a.mp3",
                "words": [{"text": "开场", "start": 0.1, "end": 0.6}],
            }],
        }, ensure_ascii=False),
        materials_json=json.dumps({"images": [{"id": "i1", "local_path": "/pic.png"}]}, ensure_ascii=False),
    )
    props = build_narrated_cut_props(job)
    clip = props["clips"][0]
    assert props["captions"] == "words"
    assert props["caption_plate"] == "bar"
    assert clip["transition_in"] == "slide"
    assert clip["look"] == "glow"
    assert clip["shine"] is True
    assert clip["words"][0]["text"] == "开场"
