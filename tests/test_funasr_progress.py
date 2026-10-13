import wave

from services.funasr_local.install import pip_invoke, reconcile_stale_install
from services.funasr_local.runtime import decode_subprocess_output
from services.funasr_local.progress import format_size_progress, overall_percent, parse_download_line, step_states
from services.funasr_local.runtime import write_state
from src.utils.paths import get_data_dir


def test_decode_subprocess_output_survives_gbk_illegal_bytes():
    assert "scipy" in decode_subprocess_output("Using cached scipy.whl")
    mixed = "Using cached ".encode("utf-8") + b"\x8d" + "包".encode("utf-8")
    out = decode_subprocess_output(mixed)
    assert "Using cached" in out
    assert "\ufffd" in out or "包" in out


def test_funasr_pip_includes_kaldi_native_fbank():
    cmd = pip_invoke(r"C:\funasr\venv\Scripts\python.exe", "install", "funasr", "kaldi-native-fbank")
    assert "kaldi-native-fbank" in cmd


def test_write_probe_wav_is_long_enough_tone(tmp_path):
    from services.funasr_local.infer import write_probe_wav

    wav = write_probe_wav(tmp_path / "probe.wav")
    with wave.open(str(wav), "rb") as fh:
        assert fh.getnchannels() == 1
        assert fh.getframerate() == 16000
        assert fh.getnframes() >= 16000
        frames = fh.readframes(fh.getnframes())
    assert any(b != 0 for b in frames)


def test_pip_invoke_uses_python_dash_m_and_tuna_index():
    cmd = pip_invoke(r"C:\funasr\venv\Scripts\python.exe", "install", "torch")
    assert cmd[:3] == [r"C:\funasr\venv\Scripts\python.exe", "-m", "pip"]
    assert "pip.exe" not in "".join(cmd)
    assert "install" in cmd and "torch" in cmd
    assert "pypi.tuna.tsinghua.edu.cn" in " ".join(cmd)
    assert "download.pytorch.org" not in " ".join(cmd)


def test_parse_cached_metadata_line():
    parsed = parse_download_line("Using cached scipy-1.17.1-cp311-cp311-win_amd64.whl.metadata (60 kB)")
    assert "scipy" in (parsed.get("filename") or "").lower() or "scipy" in (parsed.get("detail") or "").lower()


def test_parse_pip_percent_and_size():
    parsed = parse_download_line("Downloading torch-2.5.1-cp311-win_amd64.whl (203.1 MB)\n  42%|████      | 85.2/203.1 MB")
    assert parsed["percent"] == 42.0
    assert parsed["have"] == 85.2
    assert parsed["total"] == 203.1
    assert "torch" in parsed["filename"]
    assert "85.2 / 203.1 MB" in format_size_progress(parsed)


def test_overall_percent_spans_steps():
    assert overall_percent(0, 0) == 0
    # venv 8% complete -> 8
    assert overall_percent(1, 0) == 8
    # torch is index 2, weight 28, half -> 8+4+14 = 26
    assert overall_percent(2, 50) == 26
    assert overall_percent(4, 100) == 100


def test_step_states_mark_active():
    rows = step_states(2)
    assert rows[0]["state"] == "done"
    assert rows[2]["state"] == "active"
    assert rows[-1]["state"] == "pending"


def test_reconcile_stale_installing_unlocks_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    get_data_dir.cache_clear()
    write_state(
        {
            "status": "installing",
            "percent": 52,
            "progress": "52% · 安装 FunASR 工具包",
            "step": "安装 FunASR 工具包",
        }
    )
    out = reconcile_stale_install()
    assert out["status"] == "failed"
    assert "中断" in (out.get("error") or "")
    get_data_dir.cache_clear()
