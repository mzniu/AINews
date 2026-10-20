"""Launch DeepSeek Harness for one premium plan turn."""
from __future__ import annotations

import os
from pathlib import Path

from services.copy_agent.audit import harness_env
from services.copy_agent.curate import _forced_subprocess_env, _publish_session_log, dsh_sdk_installed
from services.premium_video.turns import DIRECTOR_PROMPT


class DshUnavailable(RuntimeError):
    def __init__(self) -> None:
        super().__init__("未检测到 dsh")


def run_director(workspace: Path) -> None:
    if not dsh_sdk_installed():
        raise DshUnavailable()
    import deepseek_harness

    session_root = workspace / "session"
    session_root.mkdir(parents=True, exist_ok=True)
    child_env = harness_env(dict(os.environ))
    child_env["DSH_SYSTEM_PROMPT"] = DIRECTOR_PROMPT
    child_env["DSH_HOME"] = str(session_root.resolve())
    model = child_env.get("DEEPSEEK_MODEL") or "deepseek-v4-flash"
    turn = (workspace / "turn.txt").read_text(encoding="utf-8") if (workspace / "turn.txt").is_file() else ""
    with _forced_subprocess_env(child_env):
        with deepseek_harness.DeepSeekHarness(
            provider="deepseek-official",
            model=model,
            max_tokens=16384,
            cwd=str(workspace.resolve()),
            dsh_home=str(session_root.resolve()),
            profile="sdk-minimal",
            env=child_env,
            request_timeout_seconds=180,
        ) as harness:
            harness.run(DIRECTOR_PROMPT + "\n\n" + turn, session_id="premium")
    _publish_session_log(session_root, workspace)
