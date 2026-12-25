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


def _session_persisted(session_root: Path, session_id: str) -> bool:
    sessions = session_root / "sessions"
    if not sessions.is_dir():
        return False
    for path in sessions.rglob("session.v4.jsonl"):
        if path.parent.name == session_id:
            return True
    return False


_OFFICIAL_CHAT_ROOTS = frozenset({
    "https://api.deepseek.com",
    "https://api.deepseek.com/v1",
})
_OFFICIAL_MESSAGES_ROOT = "https://api.deepseek.com/anthropic"


def messages_base_url(env: dict[str, str]) -> str:
    """Harness appends /v1/messages. The OpenAI root in settings makes that path 404."""
    raw = (env.get("DEEPSEEK_BASE_URL") or "").strip().rstrip("/")
    if not raw or raw.lower() in _OFFICIAL_CHAT_ROOTS:
        return _OFFICIAL_MESSAGES_ROOT
    return raw


def _apply_language_profile(env: dict[str, str]) -> int:
    """Use the active 语言模型 profile. Env values remain only when that profile is absent."""
    from services.model_config.registry import get_active_language_profile

    profile = get_active_language_profile() or {}
    model = str(profile.get("model") or "").strip()
    api_key = str(profile.get("api_key") or "").strip()
    base_url = str(profile.get("base_url") or "").strip()
    if model:
        env["DEEPSEEK_MODEL"] = model
    if api_key:
        env["DEEPSEEK_API_KEY"] = api_key
    if base_url:
        env["DEEPSEEK_BASE_URL"] = base_url
    if not profile:
        return 16384
    try:
        max_tokens = int(profile.get("max_tokens") or 0)
    except (TypeError, ValueError):
        max_tokens = 0
    return max_tokens if max_tokens > 0 else 16384


def _visible_turn_error(message: str) -> str:
    text = (message or "").strip()
    if not text:
        return "导演没有返回内容"
    if "Not Found" in text:
        return "模型接口地址不对，这一轮没有生成回复。"
    if "tool input is invalid JSON" in text:
        return (
            "模型一次塞了太多工具参数，流式 JSON 没收尾。"
            "请再说一句「继续写多平台文案」，导演会分四次交稿。"
        )
    return text


def _raise_if_turn_failed(result) -> None:
    if result is None:
        return
    events = getattr(result, "events", None) or []
    for event in reversed(events):
        if not isinstance(event, dict) or event.get("type") != "turn/end":
            continue
        reason = (event.get("data") or {}).get("reason") or {}
        if reason.get("kind") != "error":
            return
        error = reason.get("error") or {}
        raise RuntimeError(_visible_turn_error(str(error.get("message") or "")))
    if getattr(result, "finish_reason", None) == "error":
        raise RuntimeError(_visible_turn_error(str(getattr(result, "final_response", None) or "")))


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
    max_tokens = _apply_language_profile(child_env)
    child_env["DEEPSEEK_BASE_URL"] = messages_base_url(child_env)
    model = child_env.get("DEEPSEEK_MODEL") or "deepseek-v4-flash"
    turn = (workspace / "turn.txt").read_text(encoding="utf-8") if (workspace / "turn.txt").is_file() else ""
    with _forced_subprocess_env(child_env):
        with deepseek_harness.DeepSeekHarness(
            provider="deepseek-official",
            model=model,
            max_tokens=max_tokens,
            cwd=str(workspace.resolve()),
            dsh_home=str(session_root.resolve()),
            profile=profile,
            patches=patches,
            env=child_env,
            base_url=messages_base_url(child_env),
            request_timeout_seconds=180,
        ) as harness:
            prompt = director_system_prompt() + "\n\n" + turn
            if _session_persisted(session_root, session_id):
                session = harness.resume_session(session_id)
                session.set_working_directory(str(workspace.resolve()))
                result = session.run(prompt)
            else:
                result = harness.run(prompt, session_id=session_id)
            _raise_if_turn_failed(result)
    _publish_session_log(session_root, workspace)
