from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


def test_settings_pages_offer_digital_human_download():
    settings = (STATIC / "settings.html").read_text(encoding="utf-8")
    models = (STATIC / "model_settings.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "model_settings.js").read_text(encoding="utf-8")
    page = (STATIC / "js" / "digital_human.js").read_text(encoding="utf-8")
    for html in (settings, models):
        assert "数字人口型" in html
        assert "downloadWav2LipBtn" in html
        assert "lipSyncEngines" in html
    assert "/api/models/lipsync" in js
    assert "/api/models/lipsync/wav2lip/download" in js
    assert "/api/models/lipsync/echomimic/download" in js
    assert "downloadEchoMimicBtn" in settings
    assert "downloadEchoMimicBtn" in models
    assert "去模型配置下载" in page


def test_wav2lip_code_in_the_data_directory_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir
    from services.lip_sync.wav2lip_engine import resolve_wav2lip_root

    get_data_dir.cache_clear()
    root = tmp_path / "data" / "third_party" / "Wav2Lip"
    root.mkdir(parents=True)
    (root / "inference.py").write_text("print(1)\n", encoding="utf-8")
    assert resolve_wav2lip_root() == root
    get_data_dir.cache_clear()


def test_engine_overview_lists_the_three_engines(monkeypatch, tmp_path):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir
    from services.lip_sync.wav2lip_setup import engine_overview

    get_data_dir.cache_clear()
    payload = engine_overview()
    get_data_dir.cache_clear()
    assert [row["id"] for row in payload["engines"]] == ["echomimic", "musetalk", "wav2lip"]
    assert payload["wav2lip"]["status"] in {"idle", "ready", "failed", "downloading"}
    wav2lip = payload["engines"][2]
    assert wav2lip["available"] is False
    assert "模型配置" in wav2lip["reason"]
    echo = payload["engines"][0]
    assert echo["available"] is False
    assert "下载并部署" in echo["reason"]
    assert payload["echomimic"]["status"] in {"idle", "ready", "failed", "downloading"}


def test_echomimic_code_in_the_data_directory_is_used(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir
    from services.lip_sync.echomimic_engine import resolve_echomimic_root

    get_data_dir.cache_clear()
    root = tmp_path / "data" / "third_party" / "echomimic_v2"
    root.mkdir(parents=True)
    (root / "infer_acc.py").write_text("print(1)\n", encoding="utf-8")
    assert resolve_echomimic_root() == root
    get_data_dir.cache_clear()


def test_echomimic_requirements_skip_windows_blockers():
    from services.lip_sync.echomimic_setup import filtered_requirements

    filtered = filtered_requirements(
        "diffusers==0.31.0\n"
        "clip @ https://github.com/openai/CLIP/archive/x.zip\n"
        "decord==0.6.0\n"
        "gradio\n"
        "gradio_client==1.4.3\n"
    )
    assert "diffusers==0.31.0" in filtered
    assert "eva-decord==0.6.1" in filtered
    assert "github.com/openai/CLIP" not in filtered
    assert "gradio" not in filtered
