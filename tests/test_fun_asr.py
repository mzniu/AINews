from __future__ import annotations

from pathlib import Path

import pytest

from src.utils.paths import get_data_dir
from services.funasr_local.results import parse_funasr_generate
from services.funasr_local import runtime as fun_rt
from services.model_config.speech_asr import transcribe_wav


def test_parse_funasr_generate_text_and_timestamps():
    res = [
        {
            "text": "开头钩子 中段",
            "timestamp": [[120, 2100], [3200, 5000]],
            "sentence_info": [
                {"text": "开头钩子", "start": 120, "end": 2100},
                {"text": "中段", "start": 3200, "end": 5000},
            ],
        }
    ]
    chunks = parse_funasr_generate(res)
    assert chunks[0]["text"] == "开头钩子"
    assert chunks[0]["start"] == pytest.approx(0.12)
    assert chunks[1]["end"] == pytest.approx(5.0)

    plain = [{"text": "整段口播"}]
    assert parse_funasr_generate(plain) == [{"start": 0.0, "end": 1e9, "text": "整段口播"}]


def test_transcribe_wav_empty_when_not_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    get_data_dir.cache_clear()
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF....WAVE")
    assert transcribe_wav(wav) == []
    get_data_dir.cache_clear()


def test_transcribe_wav_uses_local_worker_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    get_data_dir.cache_clear()
    fun_rt.model_dir().mkdir(parents=True)
    (fun_rt.model_dir() / "configuration.json").write_text("{}", encoding="utf-8")
    fun_rt.venv_python().parent.mkdir(parents=True)
    fun_rt.venv_python().write_bytes(b"")
    fun_rt.write_state(
        {
            "status": "ready",
            "enabled": True,
            "tested_ok": True,
            "model_id": "FunAudioLLM/Fun-ASR-Nano-2512",
            "device": "cpu",
        }
    )
    monkeypatch.setattr(
        "services.model_config.speech_asr.run_local_transcribe",
        lambda _wav: [{"start": 0.0, "end": 1.0, "text": "本地识别"}],
    )
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF....WAVE")
    assert transcribe_wav(wav)[0]["text"] == "本地识别"
    get_data_dir.cache_clear()


def test_model_ready_requires_weight_files(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    get_data_dir.cache_clear()
    assert fun_rt.model_ready() is False
    model_dir = fun_rt.model_dir()
    model_dir.mkdir(parents=True)
    (model_dir / "configuration.json").write_text("{}", encoding="utf-8")
    assert fun_rt.model_ready() is True
    get_data_dir.cache_clear()
