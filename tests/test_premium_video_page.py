from pathlib import Path


def test_page_has_stages_and_agree():
    text = Path("static/premium_video.html").read_text(encoding="utf-8")
    assert "计划" in text and "配音" in text and "数字人" in text and "成片" in text
    assert 'id="thread"' in text
    script = Path("static/js/premium_video.js").read_text(encoding="utf-8")
    assert "/agree" in script
    assert "打开文章 " in script or "text" in script
    assert "agree_enabled" in script
