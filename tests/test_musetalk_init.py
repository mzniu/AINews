import hashlib
import json
import os
from pathlib import Path

import pytest

import services.lip_sync.musetalk_engine as engine
import services.lip_sync.musetalk_python as musetalk_python


@pytest.fixture(autouse=True)
def _isolated_musetalk_runtime(tmp_path, monkeypatch):
    monkeypatch.setattr(musetalk_python, "runtime_dir", lambda: tmp_path / "musetalk-runtime")


def _install(root: Path, python: Path) -> None:
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "inference.py").write_text("# inference\n", encoding="utf-8")
    models = root / "models"
    for rel in (
        "musetalkV15/unet.pth",
        "musetalkV15/musetalk.json",
        "whisper/config.json",
        "whisper/pytorch_model.bin",
        "sd-vae/config.json",
        "sd-vae/diffusion_pytorch_model.bin",
        "dwpose/dw-ll_ucoco_384.pth",
        "face-parse-bisent/79999_iter.pth",
        "face-parse-bisent/resnet18-5c106cde.pth",
    ):
        path = models / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    python.write_bytes(b"")


def test_initialize_rejects_a_missing_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_config_path", lambda: tmp_path / "musetalk.json")
    with pytest.raises(ValueError, match="未找到 MuseTalk 目录"):
        engine.initialize_musetalk(str(tmp_path / "missing"), str(tmp_path / "python.exe"))
    assert not (tmp_path / "musetalk.json").exists()


def test_initialize_saves_a_complete_install(tmp_path, monkeypatch):
    root = tmp_path / "MuseTalk"
    python = tmp_path / "python.exe"
    _install(root, python)
    checkpoint = tmp_path / "s3fd.pth"
    checkpoint.write_bytes(b"weights")
    monkeypatch.setattr(engine, "_config_path", lambda: tmp_path / "musetalk.json")
    monkeypatch.setattr(engine.shutil, "which", lambda name: "ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(musetalk_python, "s3fd_checkpoint_path", lambda: checkpoint)

    saved = engine.initialize_musetalk(str(root), str(python))
    assert saved["ready"] is True
    assert Path(saved["root"]) == root.resolve()
    assert engine.MuseTalkEngine().availability_reason() is None
    stored = json.loads((tmp_path / "musetalk.json").read_text(encoding="utf-8"))
    assert Path(stored["python"]) == python.resolve()


def test_inspect_musetalk_rejects_a_missing_s3fd_checkpoint(tmp_path, monkeypatch):
    root = tmp_path / "MuseTalk"
    python = tmp_path / "python.exe"
    _install(root, python)
    monkeypatch.setattr(engine.shutil, "which", lambda name: "ffmpeg" if name == "ffmpeg" else None)

    reason = engine.inspect_musetalk(engine.musetalk_layout(root, python))

    assert reason is not None
    assert "S3FD" in reason
    assert str(musetalk_python.s3fd_checkpoint_path()) in reason


def test_inspect_musetalk_accepts_bundled_ffmpeg_outside_path(tmp_path, monkeypatch):
    root = tmp_path / "MuseTalk"
    python = tmp_path / "python.exe"
    _install(root, python)
    checkpoint = tmp_path / "s3fd.pth"
    checkpoint.write_bytes(b"weights")
    ffmpeg = tmp_path / "bundle-resources" / "ffmpeg" / "ffmpeg.exe"
    ffmpeg.parent.mkdir(parents=True)
    ffmpeg.write_bytes(b"ffmpeg")
    monkeypatch.setattr(musetalk_python, "s3fd_checkpoint_path", lambda: checkpoint)
    monkeypatch.setattr(engine.shutil, "which", lambda _name: None)
    monkeypatch.setenv("AINEWS_FFMPEG_PATH", str(ffmpeg))

    reason = engine.inspect_musetalk(engine.musetalk_layout(root, python))

    assert reason is None


def test_isolated_python_env_uses_the_managed_torch_cache():
    env = musetalk_python.isolated_python_env()

    assert Path(env["TORCH_HOME"]) == musetalk_python.torch_home_dir()


def test_download_s3fd_checkpoint_verifies_and_reuses_the_cached_file(monkeypatch):
    payload = b"verified S3FD test checkpoint"
    calls = []
    monkeypatch.setattr(musetalk_python, "S3FD_SHA256", hashlib.sha256(payload).hexdigest())
    monkeypatch.setattr(musetalk_python, "S3FD_URLS", ("https://example.test/s3fd.pth",))

    def fake_download(url, destination, _on_progress=None):
        calls.append(url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)

    monkeypatch.setattr(musetalk_python, "download_file", fake_download)

    first = musetalk_python.download_s3fd_checkpoint()
    second = musetalk_python.download_s3fd_checkpoint()

    assert first == second == musetalk_python.s3fd_checkpoint_path()
    assert first.read_bytes() == payload
    assert len(calls) == 1


def test_download_s3fd_checkpoint_rejects_a_hash_mismatch(monkeypatch):
    monkeypatch.setattr(musetalk_python, "S3FD_SHA256", "0" * 64)
    monkeypatch.setattr(musetalk_python, "S3FD_URLS", ("https://example.test/s3fd.pth",))

    def fake_download(_url, destination, _on_progress=None):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"unverified weights")

    monkeypatch.setattr(musetalk_python, "download_file", fake_download)

    with pytest.raises(RuntimeError, match="SHA-256"):
        musetalk_python.download_s3fd_checkpoint()

    assert not musetalk_python.s3fd_checkpoint_path().exists()


def test_child_python_does_not_inherit_the_app_pythonhome(monkeypatch):
    monkeypatch.setenv("PYTHONHOME", r"C:\Users\aindy\AppData\Local\AINews\bundle-resources\python")
    monkeypatch.setenv("PYTHONPATH", r"C:\Users\aindy\AppData\Local\AINews\bundle-resources\python\lib")
    monkeypatch.setenv(
        "PATH",
        r"C:\Users\aindy\AppData\Local\AINews\bundle-resources\python" + os.pathsep + r"C:\Windows\System32",
    )
    env = musetalk_python.isolated_python_env({"PYTHONPATH": r"D:\tools\MuseTalk"})
    assert "PYTHONHOME" not in env
    assert env["PYTHONPATH"] == r"D:\tools\MuseTalk"
    assert "bundle-resources\\python" not in env["PATH"].lower()


def test_child_python_path_includes_configured_ffmpeg_directory(tmp_path, monkeypatch):
    ffmpeg = tmp_path / "ffmpeg" / "ffmpeg.exe"
    ffmpeg.parent.mkdir()
    ffmpeg.write_bytes(b"ffmpeg")
    monkeypatch.setenv("AINEWS_FFMPEG_PATH", str(ffmpeg))
    monkeypatch.setenv("PATH", r"C:\Windows\System32")

    env = musetalk_python.isolated_python_env()

    assert str(ffmpeg.parent.resolve()) in env["PATH"].split(os.pathsep)


def test_default_root_is_the_bundled_third_party_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_config_path", lambda: tmp_path / "musetalk.json")
    assert engine.resolve_musetalk_root() == engine.get_resource_dir() / "third_party" / "MuseTalk"


def test_pip_commands_use_cuda_118_and_prebuilt_mmcv(tmp_path):
    commands = musetalk_python.pip_commands(tmp_path / "python.exe")
    flat = [" ".join(cmd) for cmd in commands]
    assert any("torch==2.0.1" in cmd and "cu118" in cmd for cmd in flat)
    assert any("mmcv==2.0.1" in cmd and "--only-binary=mmcv" in cmd for cmd in flat)
    runtime = next(cmd for cmd in commands if "diffusers==0.30.2" in cmd)
    assert "numpy==1.23.5" in runtime
    assert "opencv-python==4.9.0.80" in runtime
    assert "transformers==4.39.2" in runtime
    assert "huggingface_hub==0.30.2" in runtime
    assert "einops==0.8.1" in runtime
    assert "gfpgan==1.3.8" not in runtime
    assert "basicsr==1.4.2" not in runtime
    assert "facexlib==0.3.0" not in runtime
    assert "3.10.11" in musetalk_python.INSTALLER_URLS[0]


def test_prepare_saves_the_isolated_python(tmp_path, monkeypatch):
    runtime = tmp_path / "musetalk-runtime"
    monkeypatch.setattr(engine, "_config_path", lambda: tmp_path / "musetalk.json")
    calls: list[list[str]] = []

    def fake_download(dest: Path, on_progress) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"installer")

    def fake_run(cmd: list[str]) -> int:
        calls.append(cmd)
        joined = " ".join(cmd)
        if "TargetDir=" in joined:
            exe = runtime / "cpython-3.10" / "python.exe"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_bytes(b"")
        elif "-m" in cmd and "venv" in cmd:
            exe = runtime / "venv" / "Scripts" / "python.exe"
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.write_bytes(b"")
        return 0

    monkeypatch.setattr(musetalk_python, "_download_installer", fake_download)
    monkeypatch.setattr(musetalk_python, "run_command", fake_run)
    monkeypatch.setattr(musetalk_python, "_cuda_available", lambda _python: False)

    def fake_download_s3fd(_on_progress=None):
        checkpoint = musetalk_python.s3fd_checkpoint_path()
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        checkpoint.write_bytes(b"verified test weights")
        return checkpoint

    monkeypatch.setattr(musetalk_python, "download_s3fd_checkpoint", fake_download_s3fd)
    root = tmp_path / "MuseTalk"
    musetalk_python._install_sync(root)

    saved = json.loads((tmp_path / "musetalk.json").read_text(encoding="utf-8"))
    assert Path(saved["root"]) == root.resolve()
    assert Path(saved["python"]) == runtime / "venv" / "Scripts" / "python.exe"
    assert musetalk_python.read_python_state()["status"] == "ready"
    assert musetalk_python.read_python_state()["cuda"] is False
    assert any("cu118" in " ".join(cmd) for cmd in calls)


def test_settings_page_has_musetalk_init():
    root = Path(__file__).resolve().parents[1] / "static"
    settings = (root / "settings.html").read_text(encoding="utf-8")
    models = (root / "model_settings.html").read_text(encoding="utf-8")
    script = (root / "js" / "model_settings.js").read_text(encoding="utf-8")
    assert 'id="initMusetalkBtn"' in settings
    assert 'id="prepareMusetalkPythonBtn"' in settings
    assert 'id="prepareMusetalkPythonBtn"' in models
    assert "/api/models/lipsync/musetalk" in script
    assert "检查并初始化" in settings


def test_manual_setup_script_uses_the_core_runtime_without_optional_restoration_stack():
    script = Path(__file__).resolve().parents[1] / "setup_musetalk_env.bat"
    text = script.read_text(encoding="utf-8")
    assert "numpy==1.23.5" in text
    assert "opencv-python==4.9.0.80" in text
    assert "diffusers==0.30.2" in text
    assert "huggingface_hub==0.30.2" in text
    assert "facexlib==0.3.0" not in text
    assert "gfpgan==1.3.8" not in text
    assert "basicsr==1.4.2" not in text


def test_cuda_probe_checks_musetalk_runtime_imports(monkeypatch, tmp_path):
    calls = []

    class Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return Completed()

    monkeypatch.setattr(musetalk_python.subprocess, "run", fake_run)
    assert musetalk_python._cuda_available(tmp_path / "python.exe") is True
    probe = calls[0][0][-1]
    assert "diffusers" in probe
    assert "transformers" in probe
    assert "mmdet" in probe
    assert "mmpose" in probe
    assert "librosa" in probe
    assert "mmcv._ext" in probe
    assert "from huggingface_hub import hf_hub_download" in probe
