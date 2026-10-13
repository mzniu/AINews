"""Built-in default copy playbook attachment."""
from __future__ import annotations

from services.copy_agent.default_playbook import load_default_playbook_body


def test_default_playbook_body_loads():
    body = load_default_playbook_body()
    assert "网友" in body or "main_line2" in body
    assert "社交货币" in body
