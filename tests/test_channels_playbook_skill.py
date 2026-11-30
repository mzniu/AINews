from pathlib import Path

from services.premium_video.skills import CATALOG

ROOT = Path("services/premium_video/skills")


def test_catalog_sends_channels_jobs_to_the_playbook():
    assert "skills/channels_playbook.md" in CATALOG
    assert "wechat_channels" in CATALOG


def test_channels_playbook_states_the_share_rules():
    text = (ROOT / "channels_playbook.md").read_text(encoding="utf-8")
    for phrase in (
        "life_impact",
        "list3",
        "news_translate",
        "one_person",
        "share_line",
        "forward_reason",
        "uses_public_figure",
        "本视频含 AI 生成内容",
    ):
        assert phrase in text
    assert "不要在口播里说" in text


def test_viral_writer_channels_cta_is_a_forward_reason():
    text = (ROOT / "viral_writer.md").read_text(encoding="utf-8")
    assert "关注本号，继续跟这条线" not in text
    assert "forward_reason" in text


def test_default_playbook_aims_at_forwarding():
    body = Path("config/default_copy_playbook.yaml").read_text(encoding="utf-8")
    assert "值得转给某个人" in body
    assert "立人设" not in body