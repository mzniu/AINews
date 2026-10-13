from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from loguru import logger

from services.funasr_local.progress import (
    STEPS,
    format_size_progress,
    overall_percent,
    parse_download_line,
    step_states,
)
from services.funasr_local.runtime import (
    DEFAULT_MODEL_ID,
    cache_dir,
    decode_subprocess_output,
    model_dir,
    public_status,
    read_state,
    root_dir,
    subprocess_child_env,
    venv_dir,
    venv_python,
    worker_script,
    write_state,
)
from src.utils.paths import get_resource_dir

_LOCK = threading.Lock()
_THREAD: threading.Thread | None = None
_PROC: subprocess.Popen | None = None

STALE_INSTALL_MSG = "安装在程序重启或进程退出后中断，请重新点击下载。"


PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
PIP_TRUSTED_HOST = "pypi.tuna.tsinghua.edu.cn"


def pip_invoke(python_exe: str | Path, *pip_args: str) -> list[str]:
    """Use `python -m pip` plus Tsinghua PyPI (default PyPI/pytorch.org is too slow in CN)."""
    return [
        str(python_exe),
        "-m",
        "pip",
        *pip_args,
        "-i",
        PIP_INDEX_URL,
        "--trusted-host",
        PIP_TRUSTED_HOST,
        "--prefer-binary",
        "--timeout",
        "120",
    ]


def _emit(step_index: int, within: float, *, detail: str = "") -> None:
    step = STEPS[min(max(step_index, 0), len(STEPS) - 1)]
    pct = overall_percent(step_index, within)
    label = step["label"]
    progress = f"{pct}% · {label}"
    if detail:
        progress = f"{progress} · {detail}"
    write_state(
        {
            "status": "installing",
            "error": None,
            "progress": progress,
            "percent": pct,
            "step": label,
            "step_id": step["id"],
            "step_index": step_index,
            "step_total": len(STEPS),
            "detail": detail,
            "steps": step_states(step_index),
        }
    )


def _run_streaming(
    cmd: list[str],
    step_index: int,
    *,
    env: dict[str, str] | None = None,
    within_range: tuple[float, float] = (0.0, 100.0),
) -> None:
    logger.info("funasr install: {}", " ".join(cmd))
    extra = {
        "PYTHONUNBUFFERED": "1",
        "PIP_PROGRESS_BAR": "on",
        "PIP_INDEX_URL": PIP_INDEX_URL,
        "PIP_TRUSTED_HOST": PIP_TRUSTED_HOST,
    }
    if env:
        extra.update(env)
    merged = subprocess_child_env(extra)
    global _PROC
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=merged,
        bufsize=0,
    )
    _PROC = proc
    assert proc.stdout is not None
    lines: queue.Queue[str | None] = queue.Queue()

    def _reader() -> None:
        try:
            buf = ""
            while True:
                chunk = proc.stdout.read(64)
                if not chunk:
                    break
                buf += decode_subprocess_output(chunk).replace("\r", "\n")
                while "\n" in buf:
                    raw, buf = buf.split("\n", 1)
                    lines.put(raw)
            if buf.strip():
                lines.put(buf)
        finally:
            lines.put(None)

    threading.Thread(target=_reader, name="funasr-pip-out", daemon=True).start()
    lo, hi = within_range
    last_emit = 0.0
    within = float(lo)
    detail = "等待 pip 输出…"
    started = time.monotonic()
    while True:
        try:
            raw = lines.get(timeout=0.4)
        except queue.Empty:
            elapsed = int(time.monotonic() - started)
            wait = f"仍在工作（已 {elapsed}s），大包下载/解压时可能暂时没有新进度"
            _emit(step_index, within, detail=f"{detail} · {wait}" if detail else wait)
            if proc.poll() is not None:
                try:
                    raw = lines.get_nowait()
                except queue.Empty:
                    break
            else:
                continue
        if raw is None:
            break
        parsed = parse_download_line(raw)
        if parsed.get("percent") is not None:
            mapped = lo + (hi - lo) * min(95.0, max(0.0, float(parsed["percent"]))) / 100.0
            within = max(within, mapped)
        piece = format_size_progress(parsed) or parsed.get("detail") or ""
        if piece:
            detail = piece
            if parsed.get("filename"):
                detail = f"{parsed['filename']} {piece}".strip()
        now = time.monotonic()
        if now - last_emit >= 0.35:
            elapsed = int(now - started)
            shown = detail if elapsed < 8 else f"{detail} · 已 {elapsed}s"
            _emit(step_index, within, detail=shown)
            last_emit = now
    code = proc.wait()
    if code != 0:
        raise RuntimeError(f"命令失败（退出码 {code}）：{' '.join(cmd[-6:])}")
    _emit(step_index, hi, detail=detail or "完成")


def _watch_dir_bytes(paths: list[Path]) -> int:
    total = 0
    for root in paths:
        if not root.exists():
            continue
        for dirpath, _names, files in os.walk(root):
            for name in files:
                try:
                    total += (Path(dirpath) / name).stat().st_size
                except OSError:
                    continue
    return total


def _run_weights(py: str, step_index: int) -> None:
    bootstrap = get_resource_dir() / "services" / "funasr_bootstrap.py"
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    dest = model_dir()
    dest.mkdir(parents=True, exist_ok=True)
    progress_file = root_dir() / "download_progress.json"
    env = subprocess_child_env(
        {
            "MODELSCOPE_CACHE": str(cache),
            "PYTHONUNBUFFERED": "1",
            "FUNASR_PROGRESS_FILE": str(progress_file),
        }
    )
    cmd = [
        py,
        str(bootstrap),
        "--model-id",
        DEFAULT_MODEL_ID,
        "--dest",
        str(dest),
        "--cache",
        str(cache),
        "--progress-file",
        str(progress_file),
    ]
    global _PROC
    logger.info("funasr weights: {}", " ".join(cmd))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, bufsize=0)
    _PROC = proc
    assert proc.stdout is not None
    last_emit = 0.0
    within = 0.0
    detail = "正在连接模型仓库…"
    baseline = _watch_dir_bytes([dest, cache])

    def _tick() -> None:
        nonlocal within, detail, last_emit
        payload: dict[str, Any] = {}
        if progress_file.is_file():
            try:
                payload = json.loads(progress_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload = {}
        if payload.get("percent") is not None:
            within = float(payload["percent"])
            n = payload.get("n")
            total = payload.get("total")
            unit = str(payload.get("unit") or "")
            if n is not None and total:
                detail = f"{n} / {total} {unit}".strip()
            elif payload.get("desc"):
                detail = str(payload["desc"])
        else:
            grown = max(0, _watch_dir_bytes([dest, cache]) - baseline)
            if grown:
                mb = grown / (1024 * 1024)
                detail = f"已写入 {mb:.0f} MB"
                within = min(95.0, mb / 20.0)  # ~2GB -> 100, cap until done
        now = time.monotonic()
        if now - last_emit >= 0.4:
            _emit(step_index, within, detail=detail)
            last_emit = now

    while proc.poll() is None:
        line = decode_subprocess_output(proc.stdout.readline())
        if line:
            parsed = parse_download_line(line)
            if parsed.get("percent") is not None:
                within = float(parsed["percent"])
            piece = format_size_progress(parsed)
            if piece:
                detail = piece
        _tick()
        if not line:
            time.sleep(0.25)
    leftover = decode_subprocess_output(proc.stdout.read())
    if leftover:
        parsed = parse_download_line(leftover)
        if parsed.get("percent") is not None:
            within = float(parsed["percent"])
    if proc.returncode != 0:
        raise RuntimeError((leftover or "权重下载失败")[-1500:])
    _emit(step_index, 100, detail="权重已就绪")


def _install_sync() -> None:
    write_state({"tested_ok": False, "enabled": False, "error": None, "percent": 0})
    _emit(0, 5, detail="准备目录")
    venv = venv_dir()
    venv.parent.mkdir(parents=True, exist_ok=True)
    if not venv_python().is_file():
        _emit(0, 20, detail="python -m venv")
        _run_streaming([sys.executable, "-m", "venv", str(venv)], 0)
    else:
        _emit(0, 100, detail="运行环境已存在")
    py = str(venv_python())
    _emit(1, 100, detail="使用 python -m pip（不升级 pip 本体）")
    _emit(2, 1, detail="清华源 pypi.tuna.tsinghua.edu.cn")
    _run_streaming(pip_invoke(py, "install", "torch"), 2)
    _emit(3, 2, detail="先装 numpy / scipy（体积大，可能需几分钟）")
    _run_streaming(pip_invoke(py, "install", "numpy", "scipy"), 3, within_range=(0.0, 55.0))
    _emit(3, 55, detail="安装 funasr / modelscope")
    _run_streaming(
        pip_invoke(
            py,
            "install",
            "funasr",
            "modelscope",
            "huggingface_hub",
            "tiktoken",
            "kaldi-native-fbank",
        ),
        3,
        within_range=(55.0, 100.0),
    )
    _emit(4, 1, detail="FunAudioLLM/Fun-ASR-Nano-2512")
    _run_weights(py, 4)
    if not worker_script().is_file():
        raise RuntimeError(f"找不到推理脚本: {worker_script()}")
    write_state(
        {
            "status": "ready",
            "progress": "下载完成（100%），请点击「测试并启用」",
            "percent": 100,
            "step": "完成",
            "step_index": len(STEPS),
            "step_total": len(STEPS),
            "detail": "请测试通过后再用于爆款拆解",
            "error": None,
            "steps": [{"id": s["id"], "label": s["label"], "state": "done"} for s in STEPS],
        }
    )


def _venv_has_fbank_backend(py: str) -> bool:
    check = (
        "import importlib.util as u, sys; "
        "sys.exit(0 if u.find_spec('kaldi_native_fbank') or u.find_spec('torchaudio') else 1)"
    )
    try:
        proc = subprocess.run(
            [py, "-c", check],
            capture_output=True,
            timeout=60,
            env=subprocess_child_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def ensure_fbank_backend() -> str | None:
    """Install kaldi-native-fbank into the isolated venv if FunASR cannot extract fbank."""
    py = str(venv_python())
    if not venv_python().is_file():
        return "本地 Fun-ASR 运行环境不完整"
    if _venv_has_fbank_backend(py):
        return None
    logger.info("funasr: installing kaldi-native-fbank into isolated venv")
    try:
        proc = subprocess.run(
            pip_invoke(py, "install", "kaldi-native-fbank"),
            capture_output=True,
            timeout=300,
            env=subprocess_child_env({"PYTHONUNBUFFERED": "1"}),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"无法安装音频特征库：{exc}"
    if proc.returncode != 0:
        err = decode_subprocess_output(proc.stderr or proc.stdout)[-400:]
        return err or "无法安装 kaldi-native-fbank"
    if not _venv_has_fbank_backend(py):
        return "kaldi-native-fbank 安装后仍无法导入"
    return None


def is_install_running() -> bool:
    t = _THREAD
    return bool(t and t.is_alive())


def _mark_stale_if_dead() -> None:
    if read_state().get("status") != "installing":
        return
    if is_install_running():
        return
    write_state(
        {
            "status": "failed",
            "error": STALE_INSTALL_MSG,
            "progress": "已中断，可重新下载",
        }
    )


def reconcile_stale_install() -> dict[str, Any]:
    with _LOCK:
        _mark_stale_if_dead()
    return public_status()


def _stop_current_proc() -> None:
    global _PROC
    proc = _PROC
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except Exception:
        proc.kill()


def cancel_install() -> dict[str, Any]:
    with _LOCK:
        _stop_current_proc()
        write_state(
            {
                "status": "failed",
                "error": "已取消下载",
                "progress": "已取消，可重新下载",
            }
        )
    return public_status()


def start_install() -> dict[str, Any]:
    global _THREAD
    with _LOCK:
        if is_install_running():
            return public_status()
        _mark_stale_if_dead()

        def _job() -> None:
            try:
                _install_sync()
            except Exception as exc:
                logger.exception("Fun-ASR 本机安装失败")
                write_state(
                    {
                        "status": "failed",
                        "error": str(exc)[-500:],
                        "progress": f"失败：{str(exc)[:180]}",
                    }
                )

        _THREAD = threading.Thread(target=_job, name="funasr-install", daemon=True)
        _emit(0, 0, detail="已开始，请保持本页打开")
        _THREAD.start()
    return public_status()
