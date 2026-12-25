"""Download EchoMimic V2 code, weights, and an isolated Python into the data directory."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from loguru import logger

from src.utils.paths import get_data_dir

_LOCK = threading.Lock()
_THREAD: threading.Thread | None = None
_PROC: subprocess.Popen | None = None
_STOP = False

_CODE_URLS = (
    "https://github.com/antgroup/echomimic_v2/archive/refs/heads/main.zip",
    "https://ghfast.top/https://github.com/antgroup/echomimic_v2/archive/refs/heads/main.zip",
    "https://ghproxy.net/https://github.com/antgroup/echomimic_v2/archive/refs/heads/main.zip",
)
_MAIN_FILES = {
    "denoising_unet_acc.pth": 3_400_035_733,
    "motion_module_acc.pth": 1_817_900_227,
    "pose_encoder.pth": 1_702_048_079,
    "reference_unet.pth": 1_631_280_213,
}
_TINY_URLS = (
    "https://openaipublic.azureedge.net/main/whisper/models/65147644a518d12f04e32d6f3b26facc3f8dd46e5390956a9424a650c0ce22b9/tiny.pt",
)
_REPO_DOWNLOADS = (
    ("stabilityai/sd-vae-ft-mse", "sd-vae-ft-mse", "config.json"),
    ("lambdalabs/sd-image-variations-diffusers", "sd-image-variations-diffusers", "unet/config.json"),
    ("facebook/wav2vec2-base-960h", "wav2vec2-base-960h", "config.json"),
)
_TORCH_INDEX = "https://download.pytorch.org/whl/cu124"
_PYPI_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
_PYPI_HOST = "pypi.tuna.tsinghua.edu.cn"


class DownloadCancelled(Exception):
    pass


def runtime_dir() -> Path:
    return get_data_dir() / "echomimic"


def code_dir() -> Path:
    return get_data_dir() / "third_party" / "echomimic_v2"


def weights_dir() -> Path:
    return code_dir() / "pretrained_weights"


def venv_python() -> Path:
    if os.name == "nt":
        return runtime_dir() / "venv" / "Scripts" / "python.exe"
    return runtime_dir() / "venv" / "bin" / "python"


def _state_path() -> Path:
    return runtime_dir() / "install.json"


def _read_state() -> dict[str, Any]:
    path = _state_path()
    if not path.is_file():
        return {"status": "idle", "percent": 0, "progress": "", "error": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"status": "idle", "percent": 0, "progress": "", "error": ""}
    return data if isinstance(data, dict) else {"status": "idle", "percent": 0, "progress": "", "error": ""}


def _write_state(**fields: Any) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    current = _read_state()
    current.update(fields)
    path.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")


def _mark_stale() -> None:
    state = _read_state()
    if state.get("status") not in {"downloading", "deploying"}:
        return
    thread = _THREAD
    if thread is not None and thread.is_alive():
        return
    _write_state(status="failed", error="部署在程序重启后中断，请重新点击下载并部署。", progress="已中断")


def weights_ready(root: Path | None = None) -> bool:
    weights = (root or code_dir()) / "pretrained_weights"
    required = [
        weights / "denoising_unet_acc.pth",
        weights / "reference_unet.pth",
        weights / "motion_module_acc.pth",
        weights / "pose_encoder.pth",
        weights / "sd-vae-ft-mse" / "config.json",
        weights / "sd-image-variations-diffusers" / "unet" / "config.json",
        weights / "audio_processor" / "tiny.pt",
    ]
    return all(path.is_file() and path.stat().st_size > 0 for path in required)


def download_status() -> dict[str, Any]:
    _mark_stale()
    state = _read_state()
    running = _THREAD is not None and _THREAD.is_alive()
    status = "downloading" if running else str(state.get("status") or "idle")
    ready_marker = runtime_dir() / "ready.json"
    return {
        "status": status,
        "percent": int(state.get("percent") or 0),
        "progress": str(state.get("progress") or ""),
        "error": str(state.get("error") or ""),
        "code_ready": (code_dir() / "infer_acc.py").is_file(),
        "weight_ready": weights_ready(),
        "python_ready": venv_python().is_file() and ready_marker.is_file(),
    }


def filtered_requirements(text: str) -> str:
    """Drop packages that fail or are unused on a Windows inference install."""
    kept: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lowered = line.lower()
        if lowered.startswith("clip @") or "github.com/openai/clip" in lowered:
            continue
        if lowered.startswith("gradio"):
            continue
        if lowered.startswith("decord"):
            kept.append("eva-decord==0.6.1")
            continue
        kept.append(line)
    return "\n".join(kept) + "\n"


def _check_stop() -> None:
    if _STOP:
        raise DownloadCancelled()


def _file_urls(repo: str, filename: str) -> tuple[str, ...]:
    return (
        f"https://hf-mirror.com/{repo}/resolve/main/{filename}",
        f"https://huggingface.co/{repo}/resolve/main/{filename}",
    )


def _download(url: str, dest: Path, start_percent: int, end_percent: int, minimum: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size >= minimum:
        _write_state(percent=end_percent, progress=f"{dest.name} 已在数据目录")
        return
    partial = dest.with_suffix(dest.suffix + ".part")
    existing = partial.stat().st_size if partial.is_file() else 0
    headers = {"User-Agent": "AINews"}
    if existing:
        headers["Range"] = f"bytes={existing}-"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        status = getattr(response, "status", 200)
        total_header = int(response.headers.get("Content-Length") or 0)
        if status == 206:
            total = existing + total_header
            done = existing
            mode = "ab"
        else:
            total = total_header or minimum
            done = 0
            mode = "wb"
        with partial.open(mode) as handle:
            while True:
                _check_stop()
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if total > 0:
                    percent = start_percent + int((end_percent - start_percent) * min(done, total) / total)
                    _write_state(
                        status="downloading",
                        percent=min(percent, end_percent),
                        progress=f"正在下载 {dest.name} · {done // (1024 * 1024)} MB",
                    )
    if partial.stat().st_size < minimum:
        raise RuntimeError(f"{dest.name} 下载不完整")
    partial.replace(dest)


def _download_first(urls: tuple[str, ...], dest: Path, start_percent: int, end_percent: int, minimum: int) -> None:
    last = ""
    for url in urls:
        _check_stop()
        try:
            _download(url, dest, start_percent, end_percent, minimum)
            return
        except DownloadCancelled:
            raise
        except Exception as exc:
            last = str(exc)
            logger.warning("EchoMimic 下载失败，尝试下一个地址: {}", last[:180])
    raise RuntimeError(last or f"下载失败: {dest.name}")


def _install_code() -> None:
    root = code_dir()
    if (root / "infer_acc.py").is_file() and (root / "assets" / "halfbody_demo" / "pose" / "01").is_dir():
        _write_state(percent=4, progress="代码已经在数据目录")
        return
    archive = root.parent / "echomimic_v2-main.zip"
    _write_state(status="downloading", percent=1, progress="正在下载 EchoMimic V2 代码")
    _download_first(_CODE_URLS, archive, 1, 3, 1_000_000)
    _check_stop()
    extract_to = root.parent / "echomimic-extract"
    if extract_to.exists():
        shutil.rmtree(extract_to)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(extract_to)
    found = next(extract_to.rglob("infer_acc.py"), None)
    if found is None:
        raise RuntimeError("压缩包里没有 EchoMimic 推理脚本")
    if root.exists():
        shutil.rmtree(root)
    shutil.move(str(found.parent), str(root))
    shutil.rmtree(extract_to, ignore_errors=True)
    archive.unlink(missing_ok=True)
    _write_state(percent=4, progress="代码已放到数据目录")


def _install_main_weights() -> None:
    weights = weights_dir()
    files = list(_MAIN_FILES.items())
    span = 48
    for index, (name, size) in enumerate(files):
        _check_stop()
        start = 4 + int(span * index / len(files))
        end = 4 + int(span * (index + 1) / len(files))
        _download_first(_file_urls("BadToBest/EchoMimicV2", name), weights / name, start, end, size - 1024)
    tiny = weights / "audio_processor" / "tiny.pt"
    _download_first(_TINY_URLS, tiny, 52, 56, 20 * 1024 * 1024)


def _run(cmd: list[str], cwd: Path | None = None) -> str:
    global _PROC
    from services.lip_sync.musetalk_python import isolated_python_env

    _check_stop()
    logger.info("echomimic deploy: {}", " ".join(cmd))
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=isolated_python_env({"HF_ENDPOINT": "https://hf-mirror.com", "HF_HUB_ENABLE_HF_TRANSFER": "0"}),
    )
    _PROC = proc
    assert proc.stdout is not None
    tail = ""
    try:
        for line in proc.stdout:
            _check_stop()
            text = line.strip()
            if text:
                tail = (tail + text + "\n")[-1500:]
                _write_state(progress=text[-180:])
        code = proc.wait()
    except DownloadCancelled:
        if proc.poll() is None:
            proc.terminate()
        raise
    finally:
        _PROC = None
    if _STOP:
        raise DownloadCancelled()
    if code not in (0, 3010):
        raise RuntimeError(f"命令失败（退出码 {code}）：{tail[-400:]}")
    return tail


def _ensure_python() -> Path:
    if os.name != "nt":
        raise RuntimeError("当前只支持在 Windows 上自动部署 EchoMimic Python")
    from services.lip_sync.musetalk_python import (
        INSTALLER_URLS,
        cpython_exe,
        download_file,
        installer_command,
    )

    shared = cpython_exe()
    base = shared if shared.is_file() else runtime_dir() / "cpython-3.10" / "python.exe"
    if not base.is_file():
        _write_state(status="deploying", percent=57, progress="正在下载 Python 3.10")
        installer = runtime_dir() / "python-3.10.11-amd64.exe"

        def _report(pct: float, detail: str) -> None:
            _check_stop()
            _write_state(percent=57 + int(pct * 0.04), progress=f"正在下载 Python 3.10 · {detail}")

        errors: list[str] = []
        for url in INSTALLER_URLS:
            try:
                download_file(url, installer, _report)
                break
            except Exception as exc:
                errors.append(str(exc)[:120])
                installer.unlink(missing_ok=True)
        else:
            raise RuntimeError("无法下载 Python 3.10：" + "；".join(errors))
        _write_state(percent=62, progress="正在安装 Python 3.10")
        _run(installer_command(installer, base.parent))
    if not base.is_file():
        raise RuntimeError(f"Python 3.10 没有安装到 {base}")
    target = venv_python()
    if not target.is_file():
        _write_state(percent=63, progress="正在创建 EchoMimic 虚拟环境")
        _run([str(base), "-m", "venv", str(target.parent.parent)])
    if not target.is_file():
        raise RuntimeError(f"虚拟环境没有创建出来: {target}")
    return target


def _snapshot_script() -> str:
    return r"""
import os, sys
from pathlib import Path
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
from huggingface_hub import snapshot_download
root = Path(sys.argv[1])
repos = [
    ("stabilityai/sd-vae-ft-mse", "sd-vae-ft-mse", "config.json"),
    ("lambdalabs/sd-image-variations-diffusers", "sd-image-variations-diffusers", "unet/config.json"),
    ("facebook/wav2vec2-base-960h", "wav2vec2-base-960h", "config.json"),
]
ignore = ["*.msgpack", "*.h5", "flax*", "tf_*", "*.ot", "rust_model*"]
for repo, folder, marker in repos:
    dest = root / folder
    if (dest / marker).is_file():
        print(f"already {folder}", flush=True)
        continue
    dest.mkdir(parents=True, exist_ok=True)
    print(f"download {repo}", flush=True)
    last = ""
    for endpoint in ("https://hf-mirror.com", "https://huggingface.co"):
        try:
            snapshot_download(repo_id=repo, local_dir=str(dest), endpoint=endpoint, ignore_patterns=ignore)
            break
        except Exception as exc:
            last = str(exc)
            print(f"retry {repo}: {last[:160]}", flush=True)
    else:
        raise SystemExit(last or repo)
    if not (dest / marker).is_file():
        raise SystemExit(f"missing {folder}/{marker}")
print("weights-ok", flush=True)
"""


def _install_extra_weights(python: Path) -> None:
    if all((weights_dir() / folder / marker).is_file() for _, folder, marker in _REPO_DOWNLOADS):
        _write_state(percent=74, progress="配套模型已经在数据目录")
        return
    _write_state(status="deploying", percent=64, progress="正在安装模型下载工具")
    _run([
        str(python), "-m", "pip", "install", "huggingface_hub==0.26.2",
        "-i", _PYPI_INDEX, "--trusted-host", _PYPI_HOST,
    ])
    script = runtime_dir() / "download_weights.py"
    script.write_text(_snapshot_script(), encoding="utf-8")
    _write_state(percent=66, progress="正在下载 VAE、底模和音频模型")
    _run([str(python), str(script), str(weights_dir())])


def _install_packages(python: Path) -> None:
    requirements = code_dir() / "requirements.txt"
    if not requirements.is_file():
        raise RuntimeError("EchoMimic 代码里没有 requirements.txt")
    filtered = runtime_dir() / "requirements.filtered.txt"
    filtered.write_text(filtered_requirements(requirements.read_text(encoding="utf-8")), encoding="utf-8")
    _write_state(status="deploying", percent=76, progress="正在安装 PyTorch（CUDA 12.4，大约 2.5 GB）")
    _run([
        str(python), "-m", "pip", "install",
        "torch==2.5.1", "torchvision==0.20.1", "torchaudio==2.5.1",
        "--index-url", _TORCH_INDEX,
    ])
    _write_state(percent=88, progress="正在安装 xformers")
    try:
        _run([
            str(python), "-m", "pip", "install", "xformers==0.0.28.post3",
            "--index-url", _TORCH_INDEX,
        ])
    except DownloadCancelled:
        raise
    except RuntimeError as exc:
        logger.warning("xformers 安装失败，推理时会改用普通注意力: {}", str(exc)[:180])
        _write_state(progress="xformers 没有装上，继续安装其余运行库")
    _write_state(percent=90, progress="正在安装 EchoMimic 运行库")
    _run([
        str(python), "-m", "pip", "install", "-r", str(filtered),
        "-i", _PYPI_INDEX, "--trusted-host", _PYPI_HOST,
    ])
    _run([
        str(python), "-m", "pip", "install", "matplotlib",
        "-i", _PYPI_INDEX, "--trusted-host", _PYPI_HOST,
    ])


def _verify(python: Path) -> None:
    _write_state(percent=97, progress="正在检查 EchoMimic 能否导入")
    code = (
        "import torch, cv2, diffusers, einops, omegaconf, matplotlib\n"
        "from src.pipelines.pipeline_echomimicv2_acc import EchoMimicV2Pipeline\n"
        "print('cuda', torch.cuda.is_available())\n"
    )
    _run([str(python), "-c", code], cwd=code_dir())
    if not weights_ready():
        raise RuntimeError("模型文件仍不完整")
    (runtime_dir() / "ready.json").write_text(
        json.dumps({"python": str(python)}, ensure_ascii=False),
        encoding="utf-8",
    )


def _job() -> None:
    try:
        _install_code()
        _install_main_weights()
        python = _ensure_python()
        _install_extra_weights(python)
        _install_packages(python)
        _verify(python)
        _write_state(status="ready", percent=100, progress="EchoMimic V2 已下载并部署", error="")
    except DownloadCancelled:
        _write_state(status="failed", error="已取消下载", progress="已取消，可重新下载")
    except Exception as exc:
        logger.exception("EchoMimic 部署失败")
        _write_state(status="failed", error=str(exc)[:300], progress=f"失败：{str(exc)[:160]}")


def start_deploy() -> dict[str, Any]:
    global _THREAD, _STOP
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return download_status()
        _STOP = False
        _write_state(status="downloading", percent=0, progress="已开始下载并部署 EchoMimic", error="")
        _THREAD = threading.Thread(target=_job, name="echomimic-deploy", daemon=True)
        _THREAD.start()
    return download_status()


def cancel_deploy() -> dict[str, Any]:
    global _STOP, _PROC
    with _LOCK:
        _STOP = True
        proc = _PROC
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        if _THREAD is None or not _THREAD.is_alive():
            _write_state(status="failed", error="已取消下载", progress="已取消，可重新下载")
    return download_status()
