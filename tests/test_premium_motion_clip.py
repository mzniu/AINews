"""A short portrait animation can replace one spoken line's picture."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.premium_video.motion_clip import (
    build_remotion_props,
    build_spec,
    insert_motion,
    resolve_huashu_engine_root,
    retain_motion,
)
from services.premium_video.plan import validate_plan
from services.premium_video.render_props import build_narrated_cut_props


SOURCE = "2024 年营收 3 万元，上一年是 1 万元。"


def _job(lines):
    return SimpleNamespace(
        id="job-motion",
        plan_json=json.dumps({"lines": lines}, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [{"id": "l1", "duration": 4, "audio_path": "a.wav"}]}),
        materials_json="{}",
        stage="plan",
    )


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    yield tmp_path / "data"
    get_data_dir.cache_clear()


def test_resolve_huashu_engine_beside_app_bundle(tmp_path, monkeypatch):
    app = tmp_path / "bundle-resources" / "app"
    app.mkdir(parents=True)
    bundled = tmp_path / "bundle-resources" / "third_party" / "huashu-art-motion"
    engine_dir = bundled / "scripts" / "engine"
    engine_dir.mkdir(parents=True)
    (engine_dir / "render.py").write_text("# stub\n", encoding="utf-8")
    data = tmp_path / "data"

    monkeypatch.setenv("AINEWS_DATA_DIR", str(data.resolve()))
    monkeypatch.setenv("AINEWS_RESOURCE_DIR", str(app.resolve()))
    from src.utils.paths import get_data_dir, get_resource_dir

    get_data_dir.cache_clear()
    get_resource_dir.cache_clear()
    assert resolve_huashu_engine_root() == bundled.resolve()
    get_data_dir.cache_clear()
    get_resource_dir.cache_clear()


def test_number_clip_is_portrait_and_rejects_invented_amounts():
    spec, _shown, error = build_spec({
        "kind": "number",
        "duration": 4,
        "number": {"label": "当年营收", "value": 3, "suffix": " 万元"},
    })
    assert error == ""
    assert spec["width"] == 1080 and spec["height"] == 1920
    assert spec["duration"] <= 8
    assert spec["grammar"] == "y5_kinetic_type"
    missing = insert_motion(
        None,
        _job([{"id": "l1", "text": "营收 3 万元。", "on_camera": False, "visual": {"type": "card", "text": "营收", "value": "3"}}]),
        {"line_id": "l1", "kind": "number", "number": {"label": "当年营收", "value": 8000, "suffix": " 万元"}},
        source_text=SOURCE,
        render=lambda _spec, _dest: "",
    )
    assert missing["ok"] is False
    assert "8000" in missing["note"]


def test_insert_keeps_the_spoken_line_and_points_at_the_video(data_dir):
    job = _job([{"id": "l1", "text": "营收 3 万元。", "source_article_id": "a1", "visual": {"type": "image", "image_id": "i1"}}])

    def render(spec, dest: Path):
        assert spec["grammar"] == "t3_finance_chart"
        dest.write_bytes(b"mp4")
        return ""

    result = insert_motion(
        None,
        job,
        {
            "line_id": "l1",
            "kind": "chart",
            "duration": 6,
            "chart": {
                "title": "营收对照",
                "unit": "万元",
                "series": [{"label": "今年", "value": 3}, {"label": "去年", "value": 1}],
                "highlight": {"index": 0, "text": "今年"},
            },
        },
        source_text=SOURCE,
        render=render,
    )
    assert result["ok"] is True
    saved = json.loads(job.plan_json)["lines"][0]
    assert saved["text"] == "营收 3 万元。"
    assert saved["visual"]["type"] == "motion"
    props = build_narrated_cut_props(job)
    assert props["clips"][0]["visual"]["path"].endswith("l1.mp4")
    assert props["clips"][0]["caption"] == ""
    errors = validate_plan(
        json.loads(job.plan_json),
        loaded_article_text={"a1": SOURCE},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert errors == []


def test_a_later_plan_keeps_the_motion_line():
    previous = {"lines": [{"id": "l1", "text": "旧", "visual": {"type": "motion", "kind": "number", "motion_id": "l1"}}]}
    kept = retain_motion({"lines": [{"id": "l1", "text": "新"}]}, previous)
    assert kept["lines"][0]["visual"]["type"] == "motion"
    replaced = retain_motion(
        {"lines": [{"id": "l1", "text": "新", "visual": {"type": "image", "image_id": "i1"}}]},
        previous,
    )
    assert replaced["lines"][0]["visual"]["type"] == "image"


def test_mechanism_uses_two_steps_and_no_character():
    spec, _shown, error = build_spec({
        "kind": "mechanism",
        "duration": 5,
        "mechanism": {"steps": [{"icon": "doc", "text": "先看原文"}, {"icon": "check", "text": "再核对数字"}]},
    })
    assert error == ""
    assert spec["grammar"] == "y3_whiteboard"
    assert spec["cues"][0]["kind"] == "draw"
    assert "character" not in json.dumps(spec, ensure_ascii=False)


def test_compare_builds_two_bar_chart():
    spec, shown, error = build_spec({
        "kind": "compare",
        "duration": 6,
        "compare": {
            "title": "营收对照",
            "unit": "万元",
            "left": {"label": "今年", "value": 3},
            "right": {"label": "去年", "value": 1},
            "highlight": "left",
        },
    })
    assert error == ""
    assert spec["grammar"] == "t3_finance_chart"
    assert len(spec["data"]["series"]) == 2
    assert "3" in shown and "1" in shown


def test_timeline_and_list_use_whiteboard():
    spec, _, error = build_spec({
        "kind": "timeline",
        "duration": 6,
        "timeline": {
            "events": [{"when": "2024", "text": "出台新规"}, {"when": "2025", "text": "试点扩大"}],
        },
    })
    assert error == "" and spec["grammar"] == "y3_whiteboard"
    spec2, _, error2 = build_spec({
        "kind": "list",
        "duration": 5,
        "list": {"items": ["先看政策", "再看落地"]},
    })
    assert error2 == "" and spec2["grammar"] == "y3_whiteboard"


def test_remotion_props_for_quote():
    props, shown, error = build_remotion_props({
        "kind": "quote",
        "duration": 5,
        "provider": "remotion",
        "quote": {"text": "行业正在变天", "source": "分析师"},
    })
    assert error == ""
    assert props["template"] == "quote"
    assert props["quote"]["text"] == "行业正在变天"


def test_director_can_ask_for_a_short_insert():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    assert "insert_motion" in source
    assert "premium_insert_motion" in source
    for word in ("edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
