from __future__ import annotations

import array
import json
import math
import os
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

from loguru import logger

from services.funasr_local.runtime import (
    decode_subprocess_output,
    model_dir,
    public_status,
    read_state,
    subprocess_child_env,
    venv_python,
    worker_script,
    write_state,
)


def write_probe_wav(path: Path, *, seconds: float = 2.0, hz: float = 440.0) -> Path:
    """Write a short 16 kHz mono tone. Silence/too-short clips crash FunASR fbank."""
    sr = 16000
    n = max(sr, int(sr * seconds))
    amp = 8000
    samples = array.array(
        "h",
        (int(amp * math.sin(2.0 * math.pi * hz * i / sr)) for i in range(n)),
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(sr)
        fh.writeframes(samples.tobytes())
    return path


def run_local_job(wav_path: Path) -> tuple[bool, list[dict[str, Any]], str]:
    py = venv_python()
    worker = worker_script()
    if not py.is_file() or not worker.is_file():
        return False, [], "本地 Fun-ASR 运行环境不完整"
    from services.funasr_local.install import ensure_fbank_backend

    missing = ensure_fbank_backend()
    if missing:
        return False, [], missing
    out = Path(tempfile.mkdtemp()) / "asr.json"
    state = read_state()
    cmd = [
        str(py),
        str(worker),
        "--model-dir",
        str(model_dir()),
        "--wav",
        str(wav_path),
        "--out",
        str(out),
        "--device",
        str(state.get("device") or "cpu"),
    ]
    env = subprocess_child_env(
        {"MODELSCOPE_CACHE": str(model_dir().parent.parent / "ms_cache")}
    )
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600, env=env, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(f"Fun-ASR worker failed: {exc}")
        return False, [], str(exc)
    if proc.returncode != 0:
        err = decode_subprocess_output(proc.stderr or proc.stdout)[-1500:]
        logger.warning(f"Fun-ASR worker stderr: {err}")
        return False, [], err or f"exit {proc.returncode}"
    if not out.is_file():
        return False, [], "未写出识别结果"
    try:
        data = json.loads(out.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return False, [], str(exc)
    chunks = data if isinstance(data, list) else []
    return True, chunks, ""


def run_local_transcribe(wav_path: Path) -> list[dict[str, Any]]:
    ok, chunks, _err = run_local_job(wav_path)
    return chunks if ok else []


def probe_local() -> dict[str, Any]:
    status = public_status()
    if not status.get("ready") and not (venv_python().is_file() and model_dir().is_dir()):
        return {"success": False, "message": "尚未下载本地 Fun-ASR，请先在本页下载", "reply": None}
    tmp = Path(tempfile.mkdtemp()) / "probe.wav"
    write_probe_wav(tmp)
    ok, chunks, err = run_local_job(tmp)
    if not ok:
        write_state({"tested_ok": False, "enabled": False, "error": err, "progress": ""})
        return {"success": False, "message": f"本地 Fun-ASR 测试失败：{err[:300]}", "reply": None}
    write_state({"tested_ok": True, "enabled": True, "status": "enabled", "error": None, "progress": "测试通过，已启用"})
    text = chunks[0]["text"] if chunks else ""
    return {
        "success": True,
        "message": "本地 Fun-ASR 可用，已启用（用于爆款拆解口播识别）",
        "reply": text[:100],
    }


def set_enabled(enabled: bool) -> dict[str, Any]:
    state = read_state()
    if enabled and not state.get("tested_ok"):
        return {**public_status(), "ok": False, "message": "请先测试通过再启用"}
    write_state({"enabled": bool(enabled), "status": "enabled" if enabled else "ready"})
    return {**public_status(), "ok": True}
