from pathlib import Path

from services.premium_video.narration import synthesize_lines


def test_clone_mismatch_fails_the_line():
    rows = synthesize_lines(
        [{"id": "l1", "text": "订单储备约500亿美元"}],
        {"voice_kind": "clone", "reference_audio_path": "/ref.wav"},
        preset_tts=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("preset")),
        clone_tts=lambda text, ref: {"audio_path": "/l1.wav", "duration": 3.0},
        transcribe=lambda _path: "完全不同的句子",
    )
    assert rows[0]["error"]
    assert rows[0]["audio_path"] == ""


def test_preset_keeps_word_boundaries():
    rows = synthesize_lines(
        [{"id": "l1", "text": "你好"}],
        {"voice_kind": "preset", "preset_voice_id": "zh-CN-YunyangNeural"},
        preset_tts=lambda text, voice: {
            "audio_path": "/l1.wav",
            "duration": 1.2,
            "words": [{"text": "你好", "start": 0.0, "end": 1.0}],
        },
        clone_tts=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("clone")),
        transcribe=lambda _path: "",
    )
    assert rows[0]["words"][0]["text"] == "你好"


def test_clone_without_word_bounds_highlights_the_whole_line():
    rows = synthesize_lines(
        [{"id": "l1", "text": "你好 世界"}],
        {"voice_kind": "clone", "reference_audio_path": "/ref.wav"},
        preset_tts=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("preset")),
        clone_tts=lambda text, ref: {"audio_path": "/l1.wav", "duration": 2.0},
        transcribe=lambda _path: "你好世界",
    )
    assert rows[0]["audio_path"] == "/l1.wav"
    assert rows[0]["words"] == [{"text": "你好 世界", "start": 0.0, "end": 2.0}]


def test_narration_source_does_not_call_the_short_form_voiceover():
    source = Path("services/premium_video/narration.py").read_text(encoding="utf-8")
    assert "render_voiceover_for_video" not in source
