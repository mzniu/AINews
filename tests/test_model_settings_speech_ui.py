from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


def test_settings_and_model_page_have_local_funasr_card():
    settings = (STATIC / "settings.html").read_text(encoding="utf-8")
    models = (STATIC / "model_settings.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "model_settings.js").read_text(encoding="utf-8")
    assert "funAsrStatus" in settings
    assert "funAsrStatus" in models
    assert "downloadFunAsrBtn" in js
    assert "testSpeechBtn" in js
    assert "/api/models/speech/local" in js
    assert "/api/models/speech/local/cancel" in js
    assert "cancelFunAsrBtn" in js
    assert "重新下载" in js
    assert "funAsrProgressWrap" in settings
    assert "funAsrProgressWrap" in models
    assert "funAsrBarFill" in js
    assert "Fun-ASR-Nano" in settings
