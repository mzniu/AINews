"""Background Remotion Studio for a premium job."""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

from services.premium_video.remotion_workspace import remotion_cli_argv

_lock = threading.Lock()
_runs: dict[str, subprocess.Popen] = {}
_ports: dict[str, int] = {}


def _pick_port(job_id: str) -> int:
    base = 3100 + (sum(ord(c) for c in job_id) % 400)
    return base


def start_studio(job_id: str, project_dir: Path) -> str:
    if not (project_dir / "package.json").is_file():
        raise RuntimeError("这个任务的出片工程还没有准备好。")
    stop_studio(job_id)
    port = _pick_port(job_id)
    cli = remotion_cli_argv(project_dir)
    env = os.environ.copy()
    env["PATH"] = str(Path(cli[0]).parent) + os.pathsep + env.get("PATH", "")
    cmd = [
        *cli,
        "studio",
        "--no-open",
        "--port",
        str(port),
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=str(project_dir),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    with _lock:
        _runs[job_id] = proc
        _ports[job_id] = port
    return f"http://127.0.0.1:{port}"


def stop_studio(job_id: str) -> None:
    with _lock:
        proc = _runs.pop(job_id, None)
        _ports.pop(job_id, None)
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


def studio_url(job_id: str) -> str | None:
    with _lock:
        port = _ports.get(job_id)
    if not port:
        return None
    return f"http://127.0.0.1:{port}"


def add_package(project_dir: Path, package: str) -> str:
    name = str(package or "").strip()
    if not name:
        raise RuntimeError("要安装哪个包？在 actions 里写上 package。")
    if not (project_dir / "package.json").is_file():
        raise RuntimeError("这个任务的出片工程还没有准备好。")
    cli = remotion_cli_argv(project_dir)
    env = os.environ.copy()
    env["PATH"] = str(Path(cli[0]).parent) + os.pathsep + env.get("PATH", "")
    result = subprocess.run(
        [*cli, "add", name],
        cwd=str(project_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(tail[-400:] if tail else "安装扩展包没有成功。")
    return f"已安装 {name}"
