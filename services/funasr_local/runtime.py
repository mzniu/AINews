from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from src.utils.paths import get_data_dir, get_resource_dir

DEFAULT_MODEL_ID = "FunAudioLLM/Fun-ASR-Nano-2512"
_STATE_NAME = "state.json"


def subprocess_child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Force UTF-8 in pip/venv/worker children so Windows GBK never decodes their stdout."""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if extra:
        env.update(extra)
    try:
        from src.utils.ffmpeg_bin import resolve_ffmpeg_exe

        ffmpeg = Path(resolve_ffmpeg_exe())
        if ffmpeg.is_file():
            env["PATH"] = str(ffmpeg.parent) + os.pathsep + env.get("PATH", "")
            env.setdefault("AINEWS_FFMPEG_PATH", str(ffmpeg))
    except Exception:
        pass
    return env


def decode_subprocess_output(data: bytes | str | None) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    return data.decode("utf-8", errors="replace")


def root_dir() -> Path:
    return get_data_dir() / "funasr"


def venv_dir() -> Path:
    return root_dir() / "venv"


def model_dir() -> Path:
    return root_dir() / "models" / "Fun-ASR-Nano-2512"


def cache_dir() -> Path:
    return root_dir() / "ms_cache"


def state_path() -> Path:
    return root_dir() / _STATE_NAME


def venv_python() -> Path:
    if os.name == "nt":
        return venv_dir() / "Scripts" / "python.exe"
    return venv_dir() / "bin" / "python"


def venv_pip() -> Path:
    if os.name == "nt":
        return venv_dir() / "Scripts" / "pip.exe"
    return venv_dir() / "bin" / "pip"


def worker_script() -> Path:
    return get_resource_dir() / "services" / "funasr_worker.py"


def default_state() -> dict[str, Any]:
    return {
        "status": "missing",
        "enabled": False,
        "tested_ok": False,
        "model_id": DEFAULT_MODEL_ID,
        "device": "cpu",
        "progress": "",
        "percent": 0,
        "step": "",
        "step_id": "",
        "step_index": 0,
        "step_total": 0,
        "detail": "",
        "steps": [],
        "error": None,
    }


def read_state() -> dict[str, Any]:
    path = state_path()
    data = default_state()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    return data


def write_state(patch: dict[str, Any]) -> dict[str, Any]:
    root_dir().mkdir(parents=True, exist_ok=True)
    data = read_state()
    data.update(patch)
    state_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def model_ready() -> bool:
    directory = model_dir()
    if not directory.is_dir():
        return False
    markers = (
        "configuration.json",
        "config.yaml",
        "config.json",
        "model.pt",
        "model.safetensors",
        "pytorch_model.bin",
    )
    return any((directory / name).is_file() for name in markers)


def venv_ready() -> bool:
    return venv_python().is_file()


def is_usable() -> bool:
    state = read_state()
    return bool(state.get("enabled") and state.get("tested_ok") and model_ready() and venv_ready())


def public_status() -> dict[str, Any]:
    state = read_state()
    ready = model_ready() and venv_ready()
    stored = str(state.get("status") or "missing")
    if stored == "installing":
        status = "installing"
    elif stored == "failed":
        status = "failed"
    elif ready and state.get("enabled") and state.get("tested_ok"):
        status = "enabled"
    elif ready:
        status = "ready"
    else:
        status = "missing"
    return {
        "status": status,
        "enabled": bool(state.get("enabled")),
        "tested_ok": bool(state.get("tested_ok")),
        "ready": ready,
        "model_id": state.get("model_id") or DEFAULT_MODEL_ID,
        "device": state.get("device") or "cpu",
        "progress": state.get("progress") or "",
        "percent": int(state.get("percent") or 0),
        "step": state.get("step") or "",
        "step_id": state.get("step_id") or "",
        "step_index": int(state.get("step_index") or 0),
        "step_total": int(state.get("step_total") or 0),
        "detail": state.get("detail") or "",
        "steps": state.get("steps") or [],
        "error": state.get("error"),
        "model_dir": str(model_dir()),
        "venv_python": str(venv_python()) if venv_ready() else "",
        "bundled": False,
    }
