"""MuseTalk 1.5 subprocess wrapper.

Inference runs in an isolated Python 3.10 environment (PyTorch CUDA 11.8 and
mmcv). That interpreter is never the desktop app's bundled Python. Resolution
order:

  1. Saved config at data/config/musetalk.json
  2. Environment variable MUSETALK_PYTHON
  3. The environment prepared from the model-settings page
  4. A pre-existing conda env named musetalk
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loguru import logger

from src.utils.ffmpeg_bin import find_ffmpeg_exe
from src.utils.paths import get_data_dir, get_resource_dir


def _config_path() -> Path:
    return get_data_dir() / "config" / "musetalk.json"


def read_musetalk_config() -> dict[str, str]:
    path = _config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        "root": str(data.get("root") or ""),
        "python": str(data.get("python") or ""),
    }


def _write_musetalk_config(root: Path, python: Path) -> None:
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"root": str(root), "python": str(python)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _find_musetalk_python() -> Path | None:
    """Return the path to the isolated MuseTalk Python, or None if not found."""
    env_val = os.environ.get("MUSETALK_PYTHON", "").strip()
    if env_val:
        candidate = Path(env_val)
        if candidate.is_file():
            return candidate
        logger.warning("MUSETALK_PYTHON 指向的路径不存在: {}", env_val)

    conda_env_name = os.environ.get("MUSETALK_CONDA_ENV", "musetalk")
    search_bases: list[Path] = []
    for base_candidate in [
        os.environ.get("CONDA_PREFIX", ""),
        str(Path.home() / "anaconda3"),
        str(Path.home() / "miniconda3"),
        r"C:\anaconda3",
        r"C:\miniconda3",
        r"C:\ProgramData\Anaconda3",
        r"C:\ProgramData\miniconda3",
        str(Path.home() / ".conda"),
    ]:
        if base_candidate:
            search_bases.append(Path(base_candidate))

    for base in search_bases:
        for rel in [
            Path("envs") / conda_env_name / "python.exe",
            Path("envs") / conda_env_name / "bin" / "python",
        ]:
            candidate = base / rel
            if candidate.is_file():
                return candidate
    return None


def resolve_musetalk_root() -> Path:
    saved = read_musetalk_config().get("root") or ""
    if saved.strip():
        return Path(saved)
    env = os.environ.get("MUSETALK_ROOT", "").strip()
    if env:
        return Path(env)
    return get_resource_dir() / "third_party" / "MuseTalk"


def resolve_musetalk_python() -> Path | None:
    saved = read_musetalk_config().get("python") or ""
    if saved.strip():
        candidate = Path(saved)
        return candidate if candidate.is_file() else None
    env_python = _find_musetalk_python()
    if env_python is not None:
        return env_python
    from services.lip_sync.musetalk_python import venv_python

    prepared = venv_python()
    return prepared if prepared.is_file() else None


@dataclass(frozen=True)
class MuseTalkLayout:
    root: Path
    python: Path | None
    inference_script: Path
    unet: Path
    unet_config: Path
    whisper_dir: Path
    vae_dir: Path
    dwpose_dir: Path
    face_parse_dir: Path


def musetalk_layout(root: Path | None = None, python: Path | None = None) -> MuseTalkLayout:
    resolved_root = root if root is not None else resolve_musetalk_root()
    models = resolved_root / "models"
    return MuseTalkLayout(
        root=resolved_root,
        python=python if python is not None else resolve_musetalk_python(),
        inference_script=resolved_root / "scripts" / "inference.py",
        unet=models / "musetalkV15" / "unet.pth",
        unet_config=models / "musetalkV15" / "musetalk.json",
        whisper_dir=models / "whisper",
        vae_dir=models / "sd-vae",
        dwpose_dir=models / "dwpose",
        face_parse_dir=models / "face-parse-bisent",
    )


def inspect_musetalk(layout: MuseTalkLayout) -> str | None:
    if not layout.root.is_dir():
        return f"未找到 MuseTalk 目录: {layout.root}"
    if not layout.inference_script.is_file():
        return f"未找到推理脚本: {layout.inference_script}"
    checks = [
        (layout.unet, "未找到 MuseTalk v1.5 UNet 模型"),
        (layout.unet_config, "未找到 UNet 配置文件"),
        (layout.whisper_dir / "config.json", "未找到 Whisper 配置文件"),
        (layout.whisper_dir / "pytorch_model.bin", "未找到 Whisper 模型文件"),
        (layout.vae_dir / "config.json", "未找到 SD-VAE 配置文件"),
        (layout.vae_dir / "diffusion_pytorch_model.bin", "未找到 SD-VAE 模型文件"),
        (layout.dwpose_dir / "dw-ll_ucoco_384.pth", "未找到 DWPose 模型文件"),
        (layout.face_parse_dir / "79999_iter.pth", "未找到 face-parse-bisent 模型文件"),
        (layout.face_parse_dir / "resnet18-5c106cde.pth", "未找到 face-parse-bisent resnet 文件"),
    ]
    for path, message in checks:
        if not path.is_file():
            return f"{message}: {path}"
    if find_ffmpeg_exe() is None:
        return "未找到 ffmpeg，可执行文件不在 PATH 中"
    if layout.python is None or not layout.python.is_file():
        return "未找到 MuseTalk 独立 Python。请在模型配置页点击「准备 Python 环境」，不要填写程序自带的 Python。"
    from services.lip_sync.musetalk_python import s3fd_checkpoint_path

    s3fd_checkpoint = s3fd_checkpoint_path()
    if not s3fd_checkpoint.is_file():
        return f"未找到 S3FD 人脸检测权重。请在模型配置页重新准备 MuseTalk Python 环境：{s3fd_checkpoint}"
    return None


def musetalk_status() -> dict[str, Any]:
    from services.lip_sync.musetalk_python import python_env_status

    saved = read_musetalk_config()
    layout = musetalk_layout()
    reason = inspect_musetalk(layout)
    env = python_env_status()
    return {
        "ready": reason is None,
        "root": saved.get("root") or "",
        "python": saved.get("python") or "",
        "resolved_root": str(layout.root),
        "resolved_python": str(layout.python or ""),
        "default_root": str(get_resource_dir() / "third_party" / "MuseTalk"),
        "python_env": env,
        "reason": reason or "",
    }


def initialize_musetalk(root: str, python: str) -> dict[str, Any]:
    root_text = (root or "").strip()
    python_text = (python or "").strip()
    if not root_text or not python_text:
        raise ValueError("请填写 MuseTalk 目录和独立 Python")
    layout = musetalk_layout(Path(root_text).expanduser().resolve(), Path(python_text).expanduser().resolve())
    reason = inspect_musetalk(layout)
    if reason:
        raise ValueError(reason)
    assert layout.python is not None
    _write_musetalk_config(layout.root, layout.python)
    return musetalk_status()

class MuseTalkEngine:
    name = "musetalk"

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def availability_reason(self) -> str | None:
        return inspect_musetalk(musetalk_layout())

    def is_available(self) -> bool:
        return self.availability_reason() is None

    def run(
        self,
        avatar_path: Path,
        audio_path: Path,
        output_path: Path,
        task: Any,
        batch_size: int,
        use_super_resolution: bool,
    ) -> None:
        layout = musetalk_layout()
        reason = inspect_musetalk(layout)
        if reason or layout.python is None:
            raise RuntimeError(f"MuseTalk 不可用: {reason or '未找到独立 Python'}")
        musetalk_python = layout.python

        avatar_abs = Path(avatar_path).resolve()
        audio_abs = Path(audio_path).resolve()
        output_abs = Path(output_path).resolve()
        output_abs.parent.mkdir(parents=True, exist_ok=True)

        # MuseTalk expects an inference config yaml pointing to video + audio
        # Create a temp yaml for this task
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False, encoding="utf-8"
        ) as cfg_file:
            cfg_path = Path(cfg_file.name)
            # Use forward slashes inside yaml to avoid YAML escape issues on Windows
            video_path_str = avatar_abs.as_posix()
            audio_path_str = audio_abs.as_posix()
            cfg_file.write(
                f"task_0:\n"
                f"  video_path: \"{video_path_str}\"\n"
                f"  audio_path: \"{audio_path_str}\"\n"
                f"  result_name: \"{output_abs.name}\"\n"
            )

        try:
            # Temporary result directory — MuseTalk writes to result_dir/v15/<output_name>
            result_dir = output_abs.parent / f"_musetalk_tmp_{output_abs.stem}"
            result_dir.mkdir(parents=True, exist_ok=True)

            from services.lip_sync.musetalk_python import isolated_python_env

            env = isolated_python_env({"PYTHONPATH": str(layout.root)})

            logger.info("使用独立 MuseTalk Python: {}", musetalk_python)

            cmd = [
                str(musetalk_python),
                str(layout.inference_script),
                "--unet_model_path", str(layout.unet),
                "--unet_config", str(layout.unet_config),
                "--whisper_dir", str(layout.whisper_dir),
                "--inference_config", str(cfg_path),
                "--result_dir", str(result_dir),
                "--version", "v15",
                "--batch_size", str(max(4, min(batch_size * 8, 32))),
                "--use_float16",
            ]

            logger.info("启动 MuseTalk 推理: {}", " ".join(cmd))
            task.update(progress=30, message="正在启动 MuseTalk AI 唇形同步引擎")

            proc = subprocess.Popen(
                cmd,
                cwd=str(layout.root),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )

            task.update(progress=35, message="MuseTalk AI 模型推理中")
            log_lines: list[str] = []
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.rstrip()
                log_lines.append(line)
                logger.info("[MuseTalk] {}", line)

            return_code = proc.wait()
            log_tail = "\n".join(log_lines[-40:])

            if return_code != 0:
                raise RuntimeError(
                    f"MuseTalk 推理失败 (exit={return_code})。末尾日志:\n{log_tail}"
                )

            # MuseTalk writes to result_dir/v15/<output_name>
            generated = result_dir / "v15" / output_abs.name
            if not generated.is_file():
                # Fallback: search for any mp4 in the result dir
                mp4_files = list(result_dir.rglob("*.mp4"))
                mp4_files = [f for f in mp4_files if "_concat" not in f.name]
                if not mp4_files:
                    raise RuntimeError(
                        f"MuseTalk 未生成输出文件，预期路径: {generated}\n末尾日志:\n{log_tail}"
                    )
                generated = mp4_files[0]
                logger.warning("使用备选输出路径: {}", generated)

            shutil.move(str(generated), str(output_abs))
            logger.info("MuseTalk 输出已保存: {}", output_abs)
            task.update(progress=90, message="MuseTalk 推理完成")

        finally:
            # Clean up temp yaml and result dir
            try:
                cfg_path.unlink(missing_ok=True)
            except Exception:
                pass
            try:
                shutil.rmtree(result_dir, ignore_errors=True)
            except Exception:
                pass
