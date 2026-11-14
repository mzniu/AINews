"""Launch DeepSeek Harness for one premium plan turn."""
from __future__ import annotations

import json
import os
from pathlib import Path

from services.copy_agent.audit import harness_env
from services.copy_agent.curate import _forced_subprocess_env, _publish_session_log, dsh_sdk_installed
from services.premium_video.dsh_profile import director_patches, materialize_premium_profile, resolve_director_profile
from services.premium_video.turns import director_system_prompt


class DshUnavailable(RuntimeError):
    def __init__(self) -> None:
        super().__init__("未检测到 dsh")


def director_session_dir(job_id: str) -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / ".local" / "share")
    path = Path(appdata) / "AINews" / "premium-director" / str(job_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _session_for(workspace: Path) -> tuple[Path, str]:
    meta = workspace / "drafts" / "job.json"
    if meta.is_file():
        try:
            job_id = str(json.loads(meta.read_text(encoding="utf-8")).get("job_id") or "")
        except json.JSONDecodeError:
            job_id = ""
        if job_id:
            return director_session_dir(job_id), f"premium-{job_id}"
    session_root = workspace / "session"
    session_root.mkdir(parents=True, exist_ok=True)
    return session_root, "premium"


def run_director(workspace: Path) -> None:
    if not dsh_sdk_installed():
        raise DshUnavailable()
    import deepseek_harness

    session_root, session_id = _session_for(workspace)
    materialize_premium_profile(session_root)
    profile = resolve_director_profile()
    patches = director_patches()
    child_env = harness_env(dict(os.environ))
    child_env["DSH_SYSTEM_PROMPT"] = director_system_prompt()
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
            profile=profile,
            patches=patches,
            env=child_env,
            request_timeout_seconds=180,
        ) as harness:
            harness.run(director_system_prompt() + "\n\n" + turn, session_id=session_id)
    _publish_session_log(session_root, workspace)
