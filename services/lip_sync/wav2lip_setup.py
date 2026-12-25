"""Download Wav2Lip code and weights into the data directory."""
from __future__ import annotations

import json
import shutil
import threading
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from loguru import logger

from services.lip_sync.model_downloader import DEFAULT_WAV2LIP_URLS
from src.utils.paths import get_data_dir

_LOCK = threading.Lock()
_THREAD: threading.Thread | None = None
_STOP = False
_MIN_WEIGHT_BYTES = 300 * 1024 * 1024
_CODE_URLS = (
    "https://github.com/Rudrabha/Wav2Lip/archive/refs/heads/master.zip",
    "https://ghfast.top/https://github.com/Rudrabha/Wav2Lip/archive/refs/heads/master.zip",
)


def _state_path() -> Path:
    return get_data_dir() / "digital_human" / "wav2lip-install.json"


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


def code_dir() -> Path:
    return get_data_dir() / "third_party" / "Wav2Lip"


def weight_path() -> Path:
    return get_data_dir() / "models" / "wav2lip" / "Wav2Lip_GAN.pth"


def download_status() -> dict[str, Any]:
    state = _read_state()
    running = _THREAD is not None and _THREAD.is_alive()
    status = str(state.get("status") or "idle")
    if running:
        status = "downloading"
    return {
        "status": status,
        "percent": int(state.get("percent") or 0),
        "progress": str(state.get("progress") or ""),
        "error": str(state.get("error") or ""),
        "code_ready": (code_dir() / "inference.py").is_file(),
        "weight_ready": weight_path().is_file() and weight_path().stat().st_size >= _MIN_WEIGHT_BYTES,
    }


def engine_overview() -> dict[str, Any]:
    from services.lip_sync.echomimic_engine import EchoMimicV2Engine
    from services.lip_sync.musetalk_engine import MuseTalkEngine
    from services.lip_sync.wav2lip_engine import Wav2LipEngine

    rows = []
    recommended = None
    for engine, label, note in (
        (EchoMimicV2Engine(), "EchoMimic V2", "照片主播。可在本页下载代码、权重和独立 Python，大约十几 GB。"),
        (MuseTalkEngine(), "MuseTalk", "视频主播。目录和独立 Python 在下面配置，权重大约数 GB。"),
        (Wav2LipEngine(), "Wav2Lip", "视频主播。代码和权重可以在这里下载，大约 400 MB。"),
    ):
        reason = engine.availability_reason()
        available = reason is None
        if available and recommended is None:
            recommended = engine.name
        rows.append(
            {
                "id": engine.name,
                "name": label,
                "available": available,
                "reason": "可以使用" if available else reason,
                "note": note,
            }
        )
    from services.lip_sync.echomimic_setup import download_status as echomimic_download_status

    return {
        "success": True,
        "engines": rows,
        "recommended": recommended,
        "wav2lip": download_status(),
        "echomimic": echomimic_download_status(),
    }


class DownloadCancelled(Exception):
    pass


def _check_stop() -> None:
    if _STOP:
        raise DownloadCancelled()


def _download(url: str, dest: Path, start_percent: int, end_percent: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_suffix(dest.suffix + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "AINews"})
    with urllib.request.urlopen(request, timeout=60) as response:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        with partial.open("wb") as handle:
            while True:
                _check_stop()
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                if total > 0:
                    percent = start_percent + int((end_percent - start_percent) * done / total)
                    _write_state(status="downloading", percent=percent, progress=f"已下载 {done // (1024 * 1024)} MB")
    if partial.stat().st_size <= 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError("下载内容为空")
    partial.replace(dest)


def _download_first(urls: tuple[str, ...], dest: Path, start_percent: int, end_percent: int) -> None:
    last = ""
    for url in urls:
        _check_stop()
        try:
            _download(url, dest, start_percent, end_percent)
            return
        except DownloadCancelled:
            raise
        except Exception as exc:
            last = str(exc)
            logger.warning("Wav2Lip 下载失败，尝试下一个地址: {}", last[:180])
            dest.with_suffix(dest.suffix + ".part").unlink(missing_ok=True)
    raise RuntimeError(last or "下载失败")


def _install_code() -> None:
    root = code_dir()
    if (root / "inference.py").is_file():
        _write_state(percent=35, progress="代码已经在数据目录")
        return
    archive = root.parent / "Wav2Lip-master.zip"
    _write_state(status="downloading", percent=5, progress="正在下载 Wav2Lip 代码")
    _download_first(_CODE_URLS, archive, 5, 30)
    _check_stop()
    extract_to = root.parent / "Wav2Lip-extract"
    if extract_to.exists():
        shutil.rmtree(extract_to)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(extract_to)
    found = next(extract_to.rglob("inference.py"), None)
    if found is None:
        raise RuntimeError("压缩包里没有 Wav2Lip 推理脚本")
    if root.exists():
        shutil.rmtree(root)
    shutil.move(str(found.parent), str(root))
    shutil.rmtree(extract_to, ignore_errors=True)
    archive.unlink(missing_ok=True)
    _write_state(percent=35, progress="代码已放到数据目录")


def _install_weight() -> None:
    dest = weight_path()
    if dest.is_file() and dest.stat().st_size >= _MIN_WEIGHT_BYTES:
        _write_state(percent=100, progress="权重已经在数据目录")
        return
    _write_state(status="downloading", percent=40, progress="正在下载 Wav2Lip 权重")
    _download_first(tuple(DEFAULT_WAV2LIP_URLS), dest, 40, 98)
    if dest.stat().st_size < _MIN_WEIGHT_BYTES:
        dest.unlink(missing_ok=True)
        raise RuntimeError("权重文件不完整")


def _job() -> None:
    try:
        _install_code()
        _install_weight()
        _write_state(status="ready", percent=100, progress="Wav2Lip 代码和权重已下载", error="")
    except DownloadCancelled:
        _write_state(status="failed", error="已取消下载", progress="已取消，可重新下载")
    except Exception as exc:
        logger.exception("Wav2Lip 下载失败")
        _write_state(status="failed", error=str(exc)[:300], progress=f"失败：{str(exc)[:160]}")


def start_download() -> dict[str, Any]:
    global _THREAD, _STOP
    with _LOCK:
        if _THREAD is not None and _THREAD.is_alive():
            return engine_overview()
        _STOP = False
        _write_state(status="downloading", percent=0, progress="已开始下载", error="")
        _THREAD = threading.Thread(target=_job, name="wav2lip-download", daemon=True)
        _THREAD.start()
    return engine_overview()


def cancel_download() -> dict[str, Any]:
    global _STOP
    with _LOCK:
        _STOP = True
        if _THREAD is None or not _THREAD.is_alive():
            _write_state(status="failed", error="已取消下载", progress="已取消，可重新下载")
    return engine_overview()
