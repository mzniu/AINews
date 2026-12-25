"""WeChat, Xiaohongshu, and image prompts stay with the film."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.premium_video.viral_copy import retain_viral_copy, save_viral_copy


SOURCE = "2024 年这家公司营收 3 万元。画面是一间放着旧显示器的工作室。"


def _job(plan=None):
    return SimpleNamespace(id="job-copy", plan_json=json.dumps(plan or {}, ensure_ascii=False), stage="plan")


def _pack():
    return {
        "wechat": {
            "title": "旧显示器还在亮",
            "body": "2024 年这家公司营收 3 万元。工作室里那台旧显示器还没关。",
            "titles": [{"text": "谁还在用这台显示器", "strategy": "好奇心缺口"}],
        },
        "xiaohongshu": {
            "title": "旧显示器还亮着",
            "body": "2024 年营收 3 万元。走进工作室，先看见那台旧显示器。",
            "tags": ["工作室", "旧设备"],
        },
        "channels": {
            "title": "显示器还亮着",
            "hook": "那台旧显示器还没关。",
            "purpose": "把这则资讯讲清楚",
            "audience": "关心这家公司的人",
            "segments": [
                {"visual": "工作室里一台旧显示器", "dialogue": "2024 年营收 3 万元。"},
                {"visual": "显示器还亮着", "dialogue": "人已经走了。"},
            ],
            "cta": "画面停在这台旧显示器上。",
        },
        "image_prompts": [
            {"role": "成片封面", "ratio": "9:16", "use": "成片封面", "prompt": "一间工作室，中央是一台还亮着的旧显示器，竖屏构图。"},
            {"role": "公众号封面", "ratio": "2.35:1", "use": "公众号封面", "prompt": "宽幅工作室，旧显示器在画面左侧。"},
        ],
    }


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    yield tmp_path / "data"
    get_data_dir.cache_clear()


def test_three_files_stay_and_keep_a_portrait_prompt(data_dir):
    job = _job()
    result = save_viral_copy(None, job, _pack(), source_text=SOURCE)
    assert result["ok"] is True
    folder = data_dir / "premium-videos" / "job-copy" / "copy"
    assert "9:16" in (folder / "image_prompts.md").read_text(encoding="utf-8")
    assert "旧显示器" in (folder / "wechat.md").read_text(encoding="utf-8")
    assert "#工作室" in (folder / "xiaohongshu.md").read_text(encoding="utf-8")
    channels = (folder / "channels.md").read_text(encoding="utf-8")
    assert "开头" in channels
    assert "画面：工作室里一台旧显示器" in channels
    assert "台词：人已经走了。" in channels
    saved = json.loads(job.plan_json)["viral_copy"]
    assert saved["portrait_count"] == 1
    assert Path(saved["image_prompts"]).is_file()


def test_missing_portrait_prompt_is_rejected(data_dir):
    pack = _pack()
    pack["image_prompts"] = [dict(pack["image_prompts"][1])]
    result = save_viral_copy(None, _job(), pack, source_text=SOURCE)
    assert result["ok"] is False
    assert "9:16" in result["note"]
    assert not (data_dir / "premium-videos" / "job-copy" / "copy").exists()


def test_amounts_missing_from_the_article_are_rejected(data_dir):
    pack = _pack()
    pack["wechat"] = dict(pack["wechat"], body="营收一下子到了 8000 万元。")
    result = save_viral_copy(None, _job(), pack, source_text=SOURCE)
    assert result["ok"] is False
    assert "8000" in result["note"]


def test_channels_script_needs_a_hook_and_separate_shots(data_dir):
    pack = _pack()
    pack["channels"] = {"hook": "", "segments": [], "cta": ""}
    result = save_viral_copy(None, _job(), pack, source_text=SOURCE)
    assert result["ok"] is False
    assert "钩子" in result["note"]


def test_absolute_claims_missing_from_the_article_are_rejected(data_dir):
    pack = _pack()
    pack["channels"]["cta"] = "这是绝对正确的判断。"
    result = save_viral_copy(None, _job(), pack, source_text=SOURCE)
    assert result["ok"] is False
    assert "绝对" in result["note"]


def test_written_connectors_are_rejected(data_dir):
    pack = _pack()
    pack["channels"]["segments"][1]["dialogue"] = "因此人已经走了。"
    result = save_viral_copy(None, _job(), pack, source_text=SOURCE)
    assert result["ok"] is False
    assert "因此" in result["note"]


def test_a_later_plan_keeps_the_saved_copy():
    previous = {"viral_copy": {"dir": "D:/copy", "portrait_count": 2}, "lines": []}
    kept = retain_viral_copy({"lines": [{"text": "新口播"}]}, previous)
    assert kept["viral_copy"]["dir"] == "D:/copy"
    assert kept["lines"][0]["text"] == "新口播"


def test_partial_copy_is_staged_until_all_platforms_are_ready(data_dir):
    job = _job()
    wechat_only = {"wechat": _pack()["wechat"]}
    result = save_viral_copy(None, job, wechat_only, source_text=SOURCE)
    assert result["ok"] is True
    assert result.get("partial") is True
    assert "小红书" in result["note"]
    plan = json.loads(job.plan_json)
    assert plan.get("viral_copy_draft", {}).get("wechat", {}).get("title")
    result = save_viral_copy(None, job, _pack(), source_text=SOURCE)
    assert result["ok"] is True
    assert "viral_copy_draft" not in json.loads(job.plan_json)


def test_director_is_told_to_write_copy_before_narration():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    assert "viral_writer.md" in source
    assert "premium_write_wechat" in source
    assert "premium_write_image_prompts" in source
    assert "write_copy" in source
    for word in ("edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
    skill = Path("services/premium_video/skills/viral_writer.md").read_text(encoding="utf-8")
    assert "9:16" in skill
    assert "小红书" in skill
    assert "公众号" in skill
    assert "视频号" in skill
    assert "开头钩子" in skill
