from services.cover_image_settings import (
    load_merged_cover_image_config,
    public_cover_image_settings,
    resolve_cover_provider,
    save_cover_image_settings,
)
from services.videostudio_moss_service import _v1_url


def test_v1_url_join():
    cfg = {"videostudio": {"api_base": "https://videostudio.alading.tech/api"}}
    assert _v1_url(cfg, "/jobs") == "https://videostudio.alading.tech/v1/jobs"
    assert _v1_url(cfg, "jobs") == "https://videostudio.alading.tech/v1/jobs"
    assert _v1_url(cfg, "/health") == "https://videostudio.alading.tech/v1/health"


def test_save_and_load_api_key(tmp_path, monkeypatch):
    monkeypatch.delenv("VIDEOSTUDIO_API_KEY", raising=False)
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    monkeypatch.setattr(
        "services.cover_image_settings.COVER_IMAGE_LOCAL_PATH",
        cfg_dir / "cover_image.local.yaml",
    )
    monkeypatch.setattr(
        "services.cover_image_settings.COVER_IMAGE_BASE_PATH",
        cfg_dir / "cover_image.yaml",
    )
    (cfg_dir / "cover_image.yaml").write_text(
        "provider: auto\nvideostudio:\n  api_base: https://example.test/api\n",
        encoding="utf-8",
    )
    save_cover_image_settings(
        {
            "provider": "moss",
            "api_key": "test-secret-key-001",
            "videostudio": {"aspect_ratio": "16:9 (Widescreen)"},
        }
    )
    merged = load_merged_cover_image_config()
    assert merged["videostudio"]["api_key"] == "test-secret-key-001"
    pub = public_cover_image_settings()
    assert pub["has_api_key"] is True
    assert pub["effective_provider"] == "moss"
    assert resolve_cover_provider(merged) == "moss"