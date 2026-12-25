import json

from services.premium_video.publish_copy import (
    build_all_publish_copy,
    build_platform_entry,
    sync_publish_copy,
)
from services.premium_video.viral_copy import save_viral_copy


def _job(plan=None):
    class Job:
        id = "job-copy"
        plan_json = json.dumps(plan or {"lines": [{"text": "第一句口播"}, {"text": "第二句补充"}]}, ensure_ascii=False)

    return Job()


def _pack():
    return {
        "wechat": {
            "title": "公众号主标题",
            "body": "第一段正文。\n\n第二段展开。",
            "tags": ["AI", "资讯"],
            "titles": [{"text": "备选标题 A"}],
        },
        "xiaohongshu": {
            "title": "小红书标题二十字内",
            "body": "笔记导语，像在跟朋友讲清楚这件事。",
            "tags": ["科技", "热点"],
        },
        "channels": {
            "title": "视频号选题",
            "hook": "你没想到吧，这件事背后还有一层。",
            "cta": "点个关注，下条继续拆。",
            "segments": [
                {"visual": "画面一", "dialogue": "先讲结论。"},
                {"visual": "画面二", "dialogue": "再补一条证据。"},
            ],
        },
        "image_prompts": [{"role": "封面", "ratio": "9:16", "prompt": "news portrait"}],
    }


SOURCE = "你没想到吧，这件事背后还有一层。先讲结论。再补一条证据。点个关注，下条继续拆。"


def test_build_platform_respects_limits():
    plan = {"viral_copy_draft": _pack()}
    blocks = {
        "wechat": plan["viral_copy_draft"]["wechat"],
        "xiaohongshu": plan["viral_copy_draft"]["xiaohongshu"],
        "channels": plan["viral_copy_draft"]["channels"],
    }
    douyin = build_platform_entry(
        "douyin",
        plan=plan,
        blocks=blocks,
        limits={"max_title_length": 55, "max_tags": 5, "max_description_length": 300},
    )
    assert len(douyin["title"]) <= 55
    assert len(douyin["tags"]) <= 5
    assert douyin["summary"]

    channels = build_platform_entry(
        "wechat_channels",
        plan=plan,
        blocks=blocks,
        limits={"max_title_length": 16, "max_tags": 10, "max_description_length": 1000},
    )
    assert len(channels["title"]) <= 16
    assert "，" not in channels["title"] and "。" not in channels["title"]


def test_save_viral_copy_stamps_publish_copy():
    job = _job()
    result = save_viral_copy(None, job, _pack(), source_text=SOURCE)
    assert result["ok"] is True
    plan = json.loads(job.plan_json)
    assert plan.get("publish_copy", {}).get("platforms")
    names = {row["platform_id"] for row in plan["publish_copy"]["platforms"]}
    assert "douyin" in names and "wechat_channels" in names


def test_sync_publish_copy_persist():
    job = _job({"title": "稿题", "lines": [{"text": "口播一句"}]})
    payload = sync_publish_copy(None, job, persist=True)
    assert payload["platforms"]
    stored = json.loads(job.plan_json)["publish_copy"]
    assert stored["platforms"][0]["title"]


def test_build_all_without_draft_uses_plan_lines():
    payload = build_all_publish_copy({"lines": [{"text": "只有口播也能出摘要"}]})
    douyin = next(row for row in payload["platforms"] if row["platform_id"] == "douyin")
    assert "口播" in douyin["summary"] or douyin["title"]