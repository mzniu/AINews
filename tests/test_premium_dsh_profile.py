from pathlib import Path

from services.premium_video.dsh_profile import (
    bundled_dsh_root,
    director_patches,
    native_tools_available,
    resolve_director_profile,
)


def test_bundled_dsh_detected_in_repo():
    root = bundled_dsh_root()
    assert root is not None
    assert (root / "patches" / "ainews-premium-tools.mjs").is_file()


def test_auto_profile_when_bundle_present(monkeypatch):
    monkeypatch.delenv("PREMIUM_DSH_PROFILE", raising=False)
    assert native_tools_available()
    assert resolve_director_profile() == "ainews-premium"
    patches = director_patches()
    assert len(patches) == 1
    assert Path(patches[0]).name == "ainews-premium-tools.patch.yml"


def test_native_patch_keeps_the_shell_and_file_tools():
    root = bundled_dsh_root()
    text = (root / "patches" / "ainews-premium-tools.patch.yml").read_text(encoding="utf-8")
    assert "insert:" in text
    assert "name: ./ainews-premium-tools.mjs" in text
    assert "disabled: true" not in text
    assert "- id: terminal-pwsh" not in text
    source = (root / "patches" / "ainews-premium-tools.mjs").read_text(encoding="utf-8")
    assert "read_text_file" in source
    assert "write_text_file" in source
    assert "list_directory" in source
    assert "premium_search_images" in source
    assert "premium_remove_watermark" in source
    assert "premium_create_publish_job" in source
    assert "premium_select_playbook" in source
    assert "premium_select_effects" in source
    assert "premium_review_frames" in source
    assert "premium_write_wechat" in source
    assert "premium_write_image_prompts" in source
    assert "premium_insert_motion" in source
    assert "video-project/src" in source
    assert "output: textOutput" in source
