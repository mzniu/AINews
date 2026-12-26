"""Built-in default copy playbook attachment."""
from __future__ import annotations

from services.copy_agent import default_playbook


def test_default_playbook_body_loads(monkeypatch, tmp_path):
    # Exercise the bundled share-first rules even when the developer has a local override.
    local = tmp_path / "default_copy_playbook.local.yaml"
    monkeypatch.setattr(default_playbook, "DEFAULT_PLAYBOOK_LOCAL", local)
    default_playbook.clear_default_playbook_cache()
    try:
        body = default_playbook.load_default_playbook_body()
        assert "网友" in body and "main_line2" in body
        assert "口播要值得转发" in body and "转发理由" in body
        assert "事实仍以文章为准" in body and "voiceover_script" in body
        local.write_text("body: 本地口播建议", encoding="utf-8")
        default_playbook.clear_default_playbook_cache()
        assert default_playbook.load_default_playbook_body() == "本地口播建议"
    finally:
        default_playbook.clear_default_playbook_cache()
