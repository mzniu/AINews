"""Director file-tool and plan-audit roots."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from services.copy_agent.audit import audit_tool_paths
from services.premium_video.workspace_video import director_audit_roots


def test_director_roots_include_resource_and_git(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AINEWS_GIT_ROOT", str(tmp_path / "git"))
    (tmp_path / "data").mkdir(parents=True)
    (tmp_path / "git").mkdir()
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    roots = director_audit_roots(workspace, "job-1")
    resolved = {path.resolve() for path in roots}
    assert (tmp_path / "data").resolve() in resolved
    assert (tmp_path / "git").resolve() in resolved


def test_tool_log_outside_path_does_not_fail_plan_audit(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir(parents=True)
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    outside = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "cmd.exe"
    plan = json.dumps({"lines": [{"text": "第一句", "visual": {"type": "image", "image_id": "a"}}]}, ensure_ascii=False)
    payload = json.dumps({"type": "tool/result", "data": {"content": plan}}, ensure_ascii=False)
    roots = director_audit_roots(workspace, "job-1")
    assert audit_tool_paths(payload + "\n", roots) == []
    tool_line = json.dumps(
        {"type": "tool/call", "data": {"arguments": {"path": str(outside)}}},
        ensure_ascii=False,
    )
    assert audit_tool_paths(tool_line + "\n", roots) == [str(outside)]