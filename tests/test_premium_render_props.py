import json
from pathlib import Path
from types import SimpleNamespace

from services.premium_video.render_props import build_narrated_cut_props


def _job(**kwargs):
    return SimpleNamespace(
        plan_json=json.dumps(kwargs.get("plan") or {}, ensure_ascii=False),
        timeline_json=json.dumps(kwargs.get("timeline") or {}, ensure_ascii=False),
        materials_json=json.dumps(kwargs.get("materials") or {}, ensure_ascii=False),
    )


def test_card_only_plan_still_builds_props():
    job = _job(
        plan={"lines": [{"id": "l1", "text": "只有卡片", "visual": {"type": "card", "text": "只有卡片", "value": ""}}]},
        timeline={"lines": [{"id": "l1", "duration": 30, "audio_path": "/a.wav"}]},
    )
    props = build_narrated_cut_props(job)
    assert props["composition"] == "NarratedCut"
    assert props["width"] == 1080 and props["height"] == 1920 and props["fps"] == 24
    assert props["clips"][0]["visual"]["type"] == "card"
    assert props["duck"] == {"db": -20, "fade": 0.2}
    assert "render_with_remotion" not in Path("services/premium_video/render_props.py").read_text(encoding="utf-8")


def test_cleaned_image_uses_cleaned_path_and_failed_keeps_original():
    cleaned = _job(
        plan={"lines": [{"id": "l1", "text": "图", "visual": {"type": "image", "image_id": "i1"}}]},
        timeline={"lines": [{"id": "l1", "duration": 30}]},
        materials={"images": [{"id": "i1", "local_path": "/orig.png", "clean": {"status": "cleaned", "cleaned_path": "/clean.png"}}]},
    )
    failed = _job(
        plan={"lines": [{"id": "l1", "text": "图", "visual": {"type": "image", "image_id": "i1"}}]},
        timeline={"lines": [{"id": "l1", "duration": 30}]},
        materials={"images": [{"id": "i1", "local_path": "/orig.png", "clean": {"status": "failed", "reason": "detect_error"}}]},
    )
    assert build_narrated_cut_props(cleaned)["clips"][0]["visual"]["path"] == "/clean.png"
    failed_props = build_narrated_cut_props(failed)
    assert failed_props["clips"][0]["visual"]["path"] == "/orig.png"
    assert failed_props["clean_notes"][0]["reason"] == "detect_error"
