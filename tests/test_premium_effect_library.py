import json
from pathlib import Path
from types import SimpleNamespace

from services.premium_video.effect_library import assign_chapters, retain_chapters
from services.premium_video.render_props import build_narrated_cut_props


def _lines(*ids):
    return [{"id": item, "text": item} for item in ids]


def test_named_effect_covers_every_line():
    updated, notes = assign_chapters({"lines": _lines("l1", "l2")}, [], name="节拍大字")
    chapter = updated["chapters"][0]
    assert chapter["effect"] == "kinetic_title"
    assert chapter["line_ids"] == ["l1", "l2"]
    assert chapter["reason"] == "用户指定"
    assert notes[0].startswith("特效已选")


def test_remotion_effect_names_resolve():
    names = {
        "模糊揭示": "blur_reveal",
        "圆窗打开": "iris_open",
        "漏光": "light_leak",
        "闪切": "flash_cut",
        "扫描线": "scanline",
        "双色": "duotone",
        "下三分": "lower_third",
        "逐字弹出": "stagger_title",
    }
    guide = Path("services/premium_video/skills/effect_library.md").read_text(encoding="utf-8")
    picture = Path("remotion/src/compositions/NarratedCut.tsx").read_text(encoding="utf-8")
    for name, effect in names.items():
        updated, notes = assign_chapters({"lines": _lines("l1")}, [], name=name)
        assert updated["chapters"][0]["effect"] == effect
        assert notes[0].startswith("特效已选")
        assert effect in guide
        assert effect in picture


def test_more_effect_names_resolve():
    names = {
        "横向擦开": "wipe_reveal",
        "时钟擦除": "clock_wipe",
        "冲击推进": "zoom_punch",
        "翻转入场": "flip_in",
        "百叶窗": "blinds",
        "胶片灼烧": "film_burn",
        "网点": "halftone",
        "引语卡": "quote_card",
    }
    guide = Path("services/premium_video/skills/effect_library.md").read_text(encoding="utf-8")
    picture = Path("remotion/src/compositions/NarratedCut.tsx").read_text(encoding="utf-8")
    for name, effect in names.items():
        updated, notes = assign_chapters({"lines": _lines("l1")}, [], name=name)
        assert updated["chapters"][0]["effect"] == effect
        assert notes[0].startswith("特效已选")
        assert effect in guide
        assert effect in picture


def test_unknown_named_effect_is_not_guessed():
    plan = {"lines": _lines("l1")}
    updated, notes = assign_chapters(plan, [], name="粒子爆炸")
    assert "chapters" not in updated
    assert "没有这个特效" in notes[0]


def test_chapters_keep_their_effects_and_cover_leftover_lines():
    updated, notes = assign_chapters(
        {"lines": _lines("l1", "l2", "l3")},
        [
            {"title": "对照", "line_ids": ["l1", "l2"], "effect": "paper_compare", "left": "甲", "right": "乙", "reason": "两种说法"},
            {"title": "乱写", "line_ids": ["l9"], "effect": "nope"},
        ],
    )
    assert [row["effect"] for row in updated["chapters"]] == ["paper_compare", "image_entrance"]
    assert updated["chapters"][0]["line_ids"] == ["l1", "l2"]
    assert updated["chapters"][0]["left"] == "甲"
    assert updated["chapters"][1]["line_ids"] == ["l3"]
    assert any("配图入场" in note for note in notes)


def test_later_plan_keeps_chapters_when_it_omits_them():
    previous = {
        "lines": _lines("l1", "l2"),
        "chapters": [{
            "id": "c1",
            "title": "观点",
            "line_ids": ["l1", "l2"],
            "effect": "kinetic_title",
            "reason": "大字",
            "headline": "争抢天才",
            "left": "",
            "right": "",
        }],
    }
    kept = retain_chapters({"lines": [{"id": "l1", "text": "改过的口播"}, {"id": "l2", "text": "乙"}]}, previous)
    assert kept["chapters"][0]["effect"] == "kinetic_title"
    assert kept["chapters"][0]["headline"] == "争抢天才"


def test_render_props_carry_the_chapter_effect():
    job = SimpleNamespace(
        plan_json=json.dumps({
            "lines": [
                {"id": "l1", "text": "一句", "visual": {"type": "card", "text": "一句", "value": ""}},
                {"id": "l2", "text": "二句", "visual": {"type": "card", "text": "二句", "value": ""}},
            ],
            "chapters": [{
                "id": "c1",
                "title": "分栏",
                "line_ids": ["l1"],
                "effect": "magazine_split",
                "headline": "短句",
                "left": "",
                "right": "",
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [
            {"id": "l1", "duration": 2},
            {"id": "l2", "duration": 2},
        ]}),
        materials_json="{}",
    )
    clips = build_narrated_cut_props(job)["clips"]
    assert clips[0]["effect"] == "magazine_split"
    assert clips[0]["effect_headline"] == "短句"
    assert clips[1]["effect"] == "image_entrance"


def test_chapter_copy_is_kept_and_missing_copy_is_called_out():
    copy = "这一章交代训练怎么被打断，两家机构各自做了什么。画面要看见训练场和两边的机构。"
    updated, notes = assign_chapters(
        {"lines": _lines("l1", "l2")},
        [{
            "title": "事实",
            "copy": copy,
            "line_ids": ["l1"],
            "effect": "image_entrance",
            "reason": "文案在铺事实",
        }],
    )
    assert updated["chapters"][0]["copy"] == copy
    assert updated["chapters"][1]["copy"] == ""
    assert notes[0].startswith("特效已选")
    assert any("其余还没有章节文案" in note for note in notes)
    assert not any("事实还没有章节文案" in note for note in notes)


def test_director_designs_from_chapter_copy():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    catalog = Path("services/premium_video/skills.py").read_text(encoding="utf-8")
    guide = Path("services/premium_video/skills/effect_library.md").read_text(encoding="utf-8")
    assert "章节文案" in source
    assert "不要只凭口播那一两句" in source
    assert "章节文案" in catalog
    assert '"copy"' in guide


def test_director_can_read_the_effect_library():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    catalog = Path("services/premium_video/skills.py").read_text(encoding="utf-8")
    guide = Path("services/premium_video/skills/effect_library.md").read_text(encoding="utf-8")
    assert "select_effects" in source
    assert "effect_library.md" in source
    assert "select_effects" in catalog
    assert "节拍大字" in guide and "杂志分栏" in guide and "纸面对照" in guide
    assert "border-left" in guide or "左侧彩色竖条" in guide
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
