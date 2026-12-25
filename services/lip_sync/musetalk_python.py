"""Prepare an isolated Python 3.10 environment for MuseTalk.

The desktop app's bundled interpreter stays untouched. Packages land under
the data directory so a later app upgrade does not delete them.
"""

from __future__ import annotations

import json
import hashlib
import os
import subprocess
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable

from loguru import logger

from src.utils.paths import get_data_dir

PYTHON_VERSION = "3.10.11"
INSTALLER_URLS = (
    f"https://mirrors.huaweicloud.com/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-amd64.exe",
    f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-amd64.exe",
)
TORCH_INDEX = "https://download.pytorch.org/whl/cu118"
PYPI_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
PYPI_HOST = "pypi.tuna.tsinghua.edu.cn"
MMCV_FIND_LINKS = "https://download.openmmlab.com/mmcv/dist/cu118/torch2.0/index.html"
S3FD_FILENAME = "s3fd-619a316812.pth"
S3FD_SHA256 = "619a31681264d3f7f7fc7a16a42cbbe8b23f31a256f75a366e5a1bcd59b33543"
S3FD_URLS = (
    "https://hf-mirror.com/chunyu-li/face-alignment/resolve/"
    "a6cb7d555a8753e65f23182ab11cb404dd2ade27/s3fd-619a316812.pth",
    "https://huggingface.co/chunyu-li/face-alignment/resolve/"
    "a6cb7d555a8753e65f23182ab11cb404dd2ade27/s3fd-619a316812.pth",
    "https://www.adrianbulat.com/downloads/python-fan/s3fd-619a316812.pth",
)
RUNTIME_PACKAGES = (
    "diffusers==0.30.2",
    "accelerate==0.28.0",
    "numpy==1.23.5",
    "opencv-python==4.9.0.80",
    "soundfile==0.12.1",
    "transformers==4.39.2",
    "huggingface_hub==0.30.2",
    "librosa==0.11.0",
    "einops==0.8.1",
    "imageio[ffmpeg]",
    "omegaconf",
    "ffmpeg-python",
    "moviepy",
    "loguru",
    "pyyaml",
    "tqdm",
    "mmengine",
)

_LOCK = threading.Lock()
_THREAD: threading.Thread | None = None
_PROC: subprocess.Popen | None = None

ProgressFn = Callable[[float, str], None]


def runtime_dir() -> Path:
    return get_data_dir() / "musetalk"


def cpython_dir() -> Path:
    return runtime_dir() / "cpython-3.10"


def cpython_exe() -> Path:
    return cpython_dir() / "python.exe"


def venv_python() -> Path:
    if os.name == "nt":
        return runtime_dir() / "venv" / "Scripts" / "python.exe"
    return runtime_dir() / "venv" / "bin" / "python"


def torch_home_dir() -> Path:
    return runtime_dir() / "torch"


def s3fd_checkpoint_path() -> Path:
    return torch_home_dir() / "hub" / "checkpoints" / S3FD_FILENAME


def _state_path() -> Path:
    return runtime_dir() / "python_state.json"


def _default_state() -> dict[str, Any]:
    return {
        "status": "missing",
        "progress": "",
        "percent": 0,
        "error": None,
        "target": str(venv_python()),
        "cuda": None,
    }


def read_python_state() -> dict[str, Any]:
    data = _default_state()
    path = _state_path()
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            loaded = None
        if isinstance(loaded, dict):
            data.update(loaded)
    data["target"] = str(venv_python())
    if data.get("status") == "missing" and venv_python().is_file():
        data["status"] = "ready"
    return data


def write_python_state(patch: dict[str, Any]) -> dict[str, Any]:
    runtime_dir().mkdir(parents=True, exist_ok=True)
    data = read_python_state()
    data.update(patch)
    data["target"] = str(venv_python())
    _state_path().write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def python_env_status() -> dict[str, Any]:
    _mark_stale_if_dead()
    return read_python_state()


def installer_command(installer: Path, target: Path) -> list[str]:
    return [
        str(installer),
        "/quiet",
        "InstallAllUsers=0",
        "PrependPath=0",
        "Include_test=0",
        "Include_doc=0",
        "Include_launcher=0",
        "Include_pip=1",
        "Shortcuts=0",
        f"TargetDir={target}",
    ]


def pip_commands(python: Path) -> list[list[str]]:
    py = str(python)
    return [
        [
            py, "-m", "pip", "install",
            "torch==2.0.1", "torchvision==0.15.2", "torchaudio==2.0.2",
            "--index-url", TORCH_INDEX,
            "--extra-index-url", PYPI_INDEX,
        ],
        [py, "-m", "pip", "install", *RUNTIME_PACKAGES, "-i", PYPI_INDEX, "--trusted-host", PYPI_HOST],
        [py, "-m", "pip", "install", "mmcv==2.0.1", "--only-binary=mmcv", "-f", MMCV_FIND_LINKS],
        [py, "-m", "pip", "install", "mmdet==3.1.0", "mmpose==1.1.0", "-i", PYPI_INDEX, "--trusted-host", PYPI_HOST],
    ]


def download_file(url: str, dest: Path, on_progress: ProgressFn | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "AINews"})
    with urllib.request.urlopen(request, timeout=60) as response:
        total = int(response.headers.get("Content-Length") or 0)
        got = 0
        with tmp.open("wb") as handle:
            while True:
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                got += len(chunk)
                if on_progress and total:
                    on_progress(min(100.0, got * 100 / total), f"{got // (1024 * 1024)} / {total // (1024 * 1024)} MB")
    if tmp.stat().st_size < 1_000_000:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Python 安装包不完整: {url}")
    tmp.replace(dest)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_s3fd_checkpoint(on_progress: ProgressFn | None = None) -> Path:
    """Install the exact S3FD weights MuseTalk's face detector loads lazily."""
    destination = s3fd_checkpoint_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file() and _sha256_file(destination) == S3FD_SHA256:
        return destination
    destination.unlink(missing_ok=True)

    errors: list[str] = []
    temp_path = destination.with_name(destination.name + ".part")
    for url in S3FD_URLS:
        try:
            download_file(url, temp_path, on_progress)
            actual_hash = _sha256_file(temp_path)
            if actual_hash != S3FD_SHA256:
                raise RuntimeError(f"S3FD SHA-256 校验失败: {actual_hash}")
            temp_path.replace(destination)
            return destination
        except Exception as exc:
            errors.append(f"{url}: {exc}")
            temp_path.unlink(missing_ok=True)
    raise RuntimeError("无法下载并验证 S3FD 人脸检测权重。" + " | ".join(errors))


def isolated_python_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Drop the desktop runtime's PYTHONHOME so another interpreter keeps its own stdlib."""
    blocked = {
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "PYTHONEXECUTABLE",
        "NUITKA_PYTHONPATH",
        "VIRTUAL_ENV",
        "VIRTUAL_ENV_PROMPT",
    }
    env = {key: value for key, value in os.environ.items() if key.upper() not in blocked}
    path_parts = []
    for part in env.get("PATH", "").split(os.pathsep):
        lowered = part.replace("/", "\\").lower()
        if "bundle-resources\\python" in lowered:
            continue
        if part:
            path_parts.append(part)
    env["PATH"] = os.pathsep.join(path_parts)
    from src.utils.ffmpeg_bin import configure_ffmpeg_env

    configure_ffmpeg_env(env)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["TORCH_HOME"] = str(torch_home_dir())
    if extra:
        env.update(extra)
    return env


def run_command(cmd: list[str]) -> int:
    global _PROC
    logger.info("musetalk python: {}", " ".join(cmd))
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=isolated_python_env(),
    )
    _PROC = proc
    assert proc.stdout is not None
    tail = ""
    for line in proc.stdout:
        tail = (tail + line)[-1500:]
        write_python_state({"detail": line.strip()[-180:]})
    code = proc.wait()
    if code not in (0, 3010):
        raise RuntimeError(f"命令失败（退出码 {code}）：{tail[-400:]}")
    return code


def _download_installer(dest: Path, on_progress: ProgressFn) -> None:
    errors: list[str] = []
    for url in INSTALLER_URLS:
        try:
            download_file(url, dest, on_progress)
            return
        except Exception as exc:
            errors.append(f"{url} ({exc})")
            if dest.exists():
                dest.unlink(missing_ok=True)
    raise RuntimeError("无法下载 Python 3.10：" + "；".join(errors))


def _install_sync(root: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("当前只支持在 Windows 上准备 MuseTalk Python")
    root.mkdir(parents=True, exist_ok=True)
    write_python_state({"status": "installing", "error": None, "percent": 2, "progress": "准备目录"})
    installer = runtime_dir() / f"python-{PYTHON_VERSION}-amd64.exe"
    if not cpython_exe().is_file():
        write_python_state({"percent": 5, "progress": "正在下载 Python 3.10"})

        def _report(pct: float, detail: str) -> None:
            write_python_state({"percent": 5 + pct * 0.15, "progress": f"正在下载 Python 3.10 · {detail}"})

        _download_installer(installer, _report)
        write_python_state({"percent": 22, "progress": "正在安装 Python 3.10"})
        run_command(installer_command(installer, cpython_dir()))
    if not cpython_exe().is_file():
        raise RuntimeError(f"Python 3.10 没有安装到 {cpython_exe()}")
    venv = runtime_dir() / "venv"
    if not venv_python().is_file():
        write_python_state({"percent": 28, "progress": "正在创建虚拟环境"})
        run_command([str(cpython_exe()), "-m", "venv", str(venv)])
    py = venv_python()
    if not py.is_file():
        raise RuntimeError(f"虚拟环境没有创建出来: {py}")
    labels = (
        (35, "正在安装 PyTorch（CUDA 11.8，大约 2 GB）"),
        (60, "正在安装 MuseTalk 运行库"),
        (80, "正在安装 mmcv"),
        (90, "正在安装检测与姿态库"),
    )
    for (percent, label), cmd in zip(labels, pip_commands(py), strict=True):
        write_python_state({"percent": percent, "progress": label})
        run_command(cmd)
    write_python_state({"percent": 96, "progress": "正在检查 PyTorch 和 mmcv"})
    cuda = _cuda_available(py)
    write_python_state({"percent": 98, "progress": "正在准备 S3FD 人脸检测权重"})
    download_s3fd_checkpoint(
        lambda pct, detail: write_python_state(
            {"percent": 98 + pct * 0.019, "progress": f"正在下载 S3FD 权重：{detail}"}
        )
    )
    from services.lip_sync.musetalk_engine import _write_musetalk_config

    _write_musetalk_config(root, py)
    note = "Python 环境已准备好。"
    if not cuda:
        note += " 还没有检测到 NVIDIA CUDA，口型推理需要显卡驱动。"
    write_python_state({"status": "ready", "percent": 100, "progress": note, "error": None, "cuda": cuda})


def _cuda_available(python: Path) -> bool:
    code = (
        "import torch, mmcv, diffusers, transformers, mmdet, mmpose, cv2\n"
        "import librosa, soundfile, omegaconf, ffmpeg\n"
        "from huggingface_hub import hf_hub_download\n"
        "import mmcv._ext\n"
        "raise SystemExit(0 if torch.cuda.is_available() else 2)\n"
    )
    proc = subprocess.run(
        [str(python), "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=isolated_python_env(),
    )
    if proc.returncode == 0:
        return True
    if proc.returncode == 2:
        return False
    detail = (proc.stderr or proc.stdout or "无法导入 torch 或 mmcv")[-400:]
    raise RuntimeError(detail)


def _mark_stale_if_dead() -> None:
    if read_python_state().get("status") != "installing":
        return
    thread = _THREAD
    if thread and thread.is_alive():
        return
    write_python_state({"status": "failed", "error": "准备在程序重启后中断，请重新点击「准备 Python 环境」。", "progress": "已中断"})


def is_prepare_running() -> bool:
    thread = _THREAD
    return bool(thread and thread.is_alive())


def cancel_prepare() -> dict[str, Any]:
    global _PROC
    with _LOCK:
        proc = _PROC
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        write_python_state({"status": "failed", "error": "已取消", "progress": "已取消，可重新准备"})
    from services.lip_sync.musetalk_engine import musetalk_status

    return musetalk_status()


def start_prepare(root: str = "") -> dict[str, Any]:
    global _THREAD
    from services.lip_sync.musetalk_engine import musetalk_status, resolve_musetalk_root

    target = Path(root).expanduser().resolve() if root.strip() else resolve_musetalk_root()
    with _LOCK:
        if is_prepare_running():
            return musetalk_status()
        _mark_stale_if_dead()

        def _job() -> None:
            try:
                _install_sync(target)
            except Exception as exc:
                logger.exception("MuseTalk Python 准备失败")
                write_python_state({"status": "failed", "error": str(exc)[-500:], "progress": f"失败：{str(exc)[:180]}"})

        _THREAD = threading.Thread(target=_job, name="musetalk-python", daemon=True)
        write_python_state({"status": "installing", "error": None, "percent": 0, "progress": "已开始准备 Python 环境"})
        _THREAD.start()
    return musetalk_status()
