"""Install the on-demand LaMa watermark cleaner and download its weights."""
from __future__ import annotations

import http.client
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from src.utils.paths import get_resource_dir

_DOWNLOAD_CODE = (
    "from simple_lama_inpainting.models.model import LAMA_MODEL_URL\n"
    "from simple_lama_inpainting.utils.util import download_model\n"
    "print(download_model(LAMA_MODEL_URL))\n"
)

_MODEL_URLS = (
    "https://github.com/enesmsahin/simple-lama-inpainting/releases/download/v0.1.0/big-lama.pt",
    "https://github.com/Sanster/models/releases/download/add_big_lama/big-lama.pt",
)
_MIN_MODEL_BYTES = 50_000_000


def find_runtime_python() -> Path | None:
    """Bundled desktop Python, then the current interpreter when it is Python."""
    resource = get_resource_dir()
    candidates = [
        resource.parent / "python" / "Scripts" / "python.exe",
        resource.parent / "python" / "python.exe",
        resource / "python" / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    exe = Path(sys.executable)
    if exe.name.lower().startswith("python") and exe.is_file():
        return exe
    return None


def extras_requirements_path() -> Path | None:
    resource = get_resource_dir()
    for candidate in (
        resource / "requirements-desktop-extras.txt",
        resource.parent / "requirements-desktop-extras.txt",
    ):
        if candidate.is_file():
            return candidate
    return None


def build_install_commands(
    python: Path,
    requirements: Path,
    *,
    need_packages: bool,
) -> list[list[str]]:
    commands: list[list[str]] = []
    if need_packages:
        commands.append([str(python), "-m", "pip", "install", "-r", str(requirements)])
    commands.append([str(python), "-c", _DOWNLOAD_CODE])
    return commands


def _hidden_process_kwargs() -> dict:
    if os.name != "nt":
        return {}
    return {"creationflags": subprocess.CREATE_NO_WINDOW}


def _can_import(python: Path, module: str) -> bool:
    completed = subprocess.run(
        [str(python), "-c", f"import {module}"],
        capture_output=True,
        text=True,
        timeout=120,
        **_hidden_process_kwargs(),
    )
    return completed.returncode == 0


def lama_cache_path() -> Path:
    """Same checkpoint path simple-lama uses through torch.hub."""
    torch_home = os.environ.get("TORCH_HOME", "").strip()
    if not torch_home:
        cache_home = os.environ.get("XDG_CACHE_HOME", "").strip() or str(Path.home() / ".cache")
        torch_home = str(Path(cache_home) / "torch")
    return Path(torch_home) / "hub" / "checkpoints" / "big-lama.pt"


def _valid_model(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < _MIN_MODEL_BYTES:
        return False
    with path.open("rb") as handle:
        return handle.read(4) == b"PK\x03\x04"


def _download_resumable(url: str, dest: Path, *, attempts: int = 8) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    expected: int | None = None
    last_error: Exception | None = None
    for attempt in range(attempts):
        have = part.stat().st_size if part.is_file() else 0
        if expected is not None and have >= expected:
            break
        request = urllib.request.Request(url, headers={"User-Agent": "AINews"})
        if have:
            request.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status = getattr(response, "status", 200)
                if status == 200 and have:
                    part.unlink(missing_ok=True)
                    have = 0
                if status == 206:
                    total = str(response.headers.get("Content-Range") or "")
                    if "/" in total and total.rsplit("/", 1)[-1].isdigit():
                        expected = int(total.rsplit("/", 1)[-1])
                elif response.headers.get("Content-Length", "").isdigit():
                    expected = int(response.headers["Content-Length"]) + have
                with part.open("ab" if have else "wb") as handle:
                    while True:
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        handle.write(chunk)
            if expected is None or part.stat().st_size >= expected:
                break
        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
            http.client.RemoteDisconnected,
            http.client.IncompleteRead,
        ) as exc:
            last_error = exc
            time.sleep(min(8, 2 ** attempt))
    else:
        raise RuntimeError("连接被中断") from last_error
    if not _valid_model(part):
        part.unlink(missing_ok=True)
        raise RuntimeError("模型文件不完整")
    part.replace(dest)


def ensure_lama_weights(dest: Path | None = None) -> Path:
    target = dest or lama_cache_path()
    if _valid_model(target):
        return target
    last_error: Exception | None = None
    partial = target.with_name(target.name + ".part")
    urls = _MODEL_URLS[:1] if partial.is_file() and partial.stat().st_size > 0 else _MODEL_URLS
    for url in urls:
        try:
            _download_resumable(url, target)
            if _valid_model(target):
                return target
        except Exception as exc:
            last_error = exc
            partial = target.with_name(target.name + ".part")
            if partial.is_file() and partial.stat().st_size < 1024:
                partial.unlink(missing_ok=True)
    raise RuntimeError("连接被中断") from last_error


def install_watermark_runtime() -> dict:
    python = find_runtime_python()
    if python is None:
        return {"success": False, "message": "找不到可用于安装的 Python。"}
    requirements = extras_requirements_path()
    if requirements is None:
        return {"success": False, "message": "缺少 requirements-desktop-extras.txt。"}
    need_packages = not (
        _can_import(python, "torch") and _can_import(python, "simple_lama_inpainting")
    )
    commands = build_install_commands(python, requirements, need_packages=need_packages)
    for command in commands:
        if "-c" in command:
            try:
                ensure_lama_weights()
            except Exception:
                return {
                    "success": False,
                    "message": "去水印模型下载中断。可以再点一次安装，已经下载的部分会接着传。",
                }
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=3600,
            **_hidden_process_kwargs(),
        )
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout or "").strip().splitlines()
            detail = " ".join(tail[-6:])[:400]
            if "RemoteDisconnected" in detail or "closed connection" in detail:
                detail = "下载去水印模型时连接被关掉了。可以再点一次安装。"
            return {"success": False, "message": f"安装失败：{detail or completed.returncode}"}
    return {
        "success": True,
        "message": "去水印组件和模型已就绪。请再点一次「去除水印」。若仍提示未安装，重启应用后再试。",
    }
