from pathlib import Path


def test_page_has_stages_and_agree():
    text = Path("static/premium_video.html").read_text(encoding="utf-8")
    assert "计划" in text and "配音" in text and "数字人" in text and "成片" in text
    assert 'id="thread"' in text
    script = Path("static/js/premium_video.js").read_text(encoding="utf-8")
    assert "/agree" in script
    assert "打开文章 " in script or "text" in script
    assert "agree_enabled" in script
    assert "这一步还在进行" in script
    assert "配图" in script
    assert "evidence_asset_id" in script
    assert "source_url" in script
    assert "data-evidence-save" in script
    assert "data-crop-field" in script
    assert "data-crop-preview" in script
    assert "当前证据图已缺失，请重新选择" in script
    assert "裁切范围必须在素材边界内" in script
    assert "method: 'PUT'" in script
    assert "pv-skill" in script
    assert "正在处理，请稍等" in script
    assert 'id="pv-profile"' in text
    assert 'id="pv-cut-panel"' in text
    assert 'id="pv-cut-toggle"' in text
    assert "/profile" in script
    assert "正在生成配音" in script
    assert "配音还没有开始" in script
    page = Path("static/digital_human.html").read_text(encoding="utf-8")
    human = Path("static/js/digital_human.js").read_text(encoding="utf-8")
    assert "保存并试听" in page
    assert "已配置的主播" in page
    assert "host-edit" in human
    assert "host-delete" in human
    assert "method: 'DELETE'" in human
    assert "method: editingId ? 'PATCH' : 'POST'" in human
    assert "只配音，不出镜" in page
    assert "/profiles/" in human and "/test" in human
    assert "return send(" not in script
