from __future__ import annotations

from pathlib import Path

import pytest

from src.utils.paths import get_data_dir
from services.funasr_local.results import parse_funasr_generate
from services.funasr_worker import align_log_probs, parse_result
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


def test_align_log_probs_recovers_token_spans():
    blank_a_blank_b = [
        [0.0, -8.0, -8.0],
        [-8.0, 0.0, -8.0],
        [0.0, -8.0, -8.0],
        [-8.0, -8.0, 0.0],
        [0.0, -8.0, -8.0],
    ]
    items = align_log_probs(blank_a_blank_b, [1, 2], blank=0)
    assert [(row["token"], row["start_time"], row["end_time"]) for row in items] == [
        (1, 1, 2),
        (2, 3, 4),
    ]
    assert items[0]["score"] == pytest.approx(1.0, abs=0.01)

    squeezed = [
        [-8.0, 0.0, -8.0],
        [-8.0, -8.0, 0.0],
    ]
    skipped = align_log_probs(squeezed, [1, 2], blank=0)
    assert [row["token"] for row in skipped] == [1, 2]


def test_parse_result_splits_token_timestamps_into_phrases():
    raw = [
        {
            "text": "你好。世界",
            "timestamps": [
                {"token": "你", "start_time": 0.0, "end_time": 0.12},
                {"token": "好", "start_time": 0.12, "end_time": 0.24},
                {"token": "。", "start_time": 0.24, "end_time": 0.30},
                {"token": "世", "start_time": 1.20, "end_time": 1.32},
                {"token": "界", "start_time": 1.32, "end_time": 1.50},
            ],
        }
    ]
    chunks = parse_result(raw)
    assert chunks[0]["text"] == "你好。"
    assert chunks[0]["start"] == pytest.approx(0.0)
    assert chunks[0]["end"] == pytest.approx(0.30)
    assert chunks[1]["text"] == "世界"
    assert chunks[1]["end"] == pytest.approx(1.50)
    assert parse_funasr_generate(raw) == chunks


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
