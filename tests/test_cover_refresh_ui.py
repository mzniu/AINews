"""Library cover refresh follows the live template and busts the image cache."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_JS = ROOT / "static" / "js" / "ingestion_library.js"


def test_library_save_warns_before_keeping_overlong_titles():
    js = LIBRARY_JS.read_text(encoding="utf-8")
    assert "draftLengthReminders" in js
    assert "超出建议长度" in js
    assert "不会自动截断" in js
    assert "confirmOverlongDraft" in js


def test_library_preview_can_remove_watermark():
    html = (ROOT / "static" / "ingestion_library.html").read_text(encoding="utf-8")
    js = LIBRARY_JS.read_text(encoding="utf-8")
    assert 'id="imagePreviewRemoveWatermarkBtn"' in html
    assert 'id="imagePreviewInstallWatermarkBtn"' in html
    assert "去除水印" in html
    assert "removeWatermarkInPreview" in js
    assert "imagePreviewSaveReplaceBtn" in js
    assert "lama_unavailable" in js
    assert "/api/watermark-runtime/install" in js


def test_library_rerender_uses_live_template_and_busts_cover_cache():
    js = LIBRARY_JS.read_text(encoding="utf-8")
    assert "renderTemplateCache" not in js
    assert "select.value = data.default_template_id" not in js
    assert "generated_cover_rev" in js
    assert "cover/retry${" in js or "cover/retry?" in js
    assert "template_id=" in js
