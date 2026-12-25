from pathlib import Path


def test_digital_human_copy_points_at_the_media_agent():
    script = Path("static/js/digital_human.js").read_text(encoding="utf-8")
    assert "精品视频" not in script
    assert "自媒体 Agent" in script
    assert "回到自媒体 Agent 可以选择这份方案" in script
