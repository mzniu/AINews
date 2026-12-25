import json

from services.premium_video.content_studio_brief import (
    suggest_content_studio_actions,
    studio_turn_brief,
)
from services.premium_video.cover_brief import build_cover_brief, sync_content_studio
from services.premium_video.humanize_copy import humanize_draft, humanize_paragraph
from services.premium_video.title_suggestions import build_title_suggestions


def test_humanize_strips_written_connectors():
    text = "此外，因此市场回暖。综上所述要点明确。"
    cleaned = humanize_paragraph(text)
    assert "此外" not in cleaned
    assert "综上所述" not in cleaned


def test_humanize_draft_wechat_style():
    draft = {
        "wechat": {
            "style": "khazix",
            "title": "此外测试标题",
            "body": "此外第一段。\n\n因此第二段。",
        },
    }
    out = humanize_draft(draft, style="khazix")
    assert out["wechat"]["style"] == "khazix"
    assert "此外" not in out["wechat"]["body"]


def test_title_suggestions_from_draft():
    plan = {
        "title": "片头标题",
        "viral_copy_draft": {
            "wechat": {"title": "公号主标题", "titles": [{"text": "备选 A", "strategy": "好奇"}]},
            "channels": {"hook": "开头钩子", "title": "视频号标题"},
        },
    }
    payload = build_title_suggestions(plan)
    assert payload["candidates"]
    assert any(row["text"] == "公号主标题" for row in payload["candidates"])
    assert payload["by_platform"]


def test_studio_turn_brief_suggests_next_tool():
    plan = {
        "lines": [{"text": "口播"}],
        "chapters": [{"title": "章", "copy": "章节文案"}],
        "viral_copy_draft": {},
        "meta": {"copy_style": "khazix"},
    }
    note = studio_turn_brief(plan, stage="plan", user_phrase="做一篇卡兹克公号")
    assert "premium_write_wechat" in note
    assert "khazix" in note


def test_cover_brief_and_sync(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    plan = {
        "lines": [{"text": "第一句钩子"}],
        "viral_copy_draft": {
            "wechat": {"title": "测试标题"},
            "image_prompts": [{"role": "封面", "ratio": "9:16", "prompt": "竖屏封面"}],
        },
    }
    brief = build_cover_brief(plan, job_id="job-cs")
    assert brief["hook"] == "第一句钩子"
    studio = sync_content_studio(plan, "job-cs", persist=True)
    assert studio["cover_brief"]["title_line"] == "测试标题"
    folder = tmp_path / "data" / "premium-videos" / "job-cs" / "cover"
    assert (folder / "brief.json").is_file()
    get_data_dir.cache_clear()
