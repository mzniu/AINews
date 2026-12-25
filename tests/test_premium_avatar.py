import json
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.premium_video.avatar import render_avatar_lines


def test_production_run_ai_supplies_a_progress_target_for_noninteractive_renders(monkeypatch):
    from types import SimpleNamespace

    from services.premium_video.avatar import production_run_ai

    captured = {}
    monkeypatch.setattr(
        "services.lip_sync.engine_manager.lip_sync_engine_manager",
        SimpleNamespace(run_ai=lambda **kwargs: captured.update(kwargs)),
    )

    production_run_ai(
        engine="musetalk",
        avatar="avatar.mp4",
        audio="voice.mp3",
        batch_size=4,
        use_super_resolution=False,
    )

    progress = captured["task"]
    progress.update(progress=30, message="test")


def test_trims_to_line_audio_and_fails_when_still_short():
    calls = []

    def run_ai(**kwargs):
        calls.append(kwargs["engine"])
        return "/raw.mp4"

    rows = render_avatar_lines(
        [{"id": "l1", "on_camera": True, "text": "甲"}, {"id": "l2", "on_camera": False, "text": "乙"}],
        {
            "lines": [
                {"id": "l1", "audio_path": "/l1.wav", "duration": 4.0},
                {"id": "l2", "audio_path": "/l2.wav", "duration": 4.0},
            ]
        },
        {"avatar_path": "/a.mp4", "resolved_engine": "musetalk", "batch_size": 4},
        run_ai=run_ai,
        probe_duration=lambda _path: 2.5,
        trim=lambda src, sec: "/short.mp4",
    )
    assert calls == ["musetalk"]
    assert rows[0]["error"]
    assert rows[0]["avatar_path"] == ""


def test_matching_duration_keeps_the_clip():
    rows = render_avatar_lines(
        [{"id": "l1", "on_camera": True, "text": "甲"}],
        {"lines": [{"id": "l1", "audio_path": "/l1.wav", "duration": 4.0}]},
        {"avatar_path": "/a.mp4", "resolved_engine": "musetalk", "batch_size": 4},
        run_ai=lambda **_kwargs: "/raw.mp4",
        probe_duration=lambda _path: 4.0,
        trim=lambda src, sec: "/ok.mp4",
    )
    assert rows[0]["avatar_path"] == "/ok.mp4"
    assert rows[0]["error"] == ""


def test_on_camera_lines_run_one_at_a_time():
    state = {"inside": False, "count": 0}

    def run_ai(**_kwargs):
        assert state["inside"] is False
        state["inside"] = True
        state["count"] += 1
        state["inside"] = False
        return "/raw.mp4"

    render_avatar_lines(
        [{"id": "l1", "on_camera": True}, {"id": "l2", "on_camera": True}],
        {"lines": [{"id": "l1", "duration": 4.0}, {"id": "l2", "duration": 4.0}]},
        {"resolved_engine": "wav2lip"},
        run_ai=run_ai,
        probe_duration=lambda _path: 4.0,
        trim=lambda src, sec: "/ok.mp4",
    )
    assert state["count"] == 2


def test_continuous_sync_uses_all_narration_in_plan_order_and_checks_video_duration(tmp_path):
    from services.premium_video.avatar import render_continuous_avatar

    first, second = (tmp_path / name for name in ("first.wav", "second.wav"))
    for audio in (first, second):
        audio.touch()
    avatar = tmp_path / "authorized.mp4"
    avatar.touch()
    lines = [{"id": "first", "on_camera": False}, {"id": "second", "on_camera": True}]
    timeline = {"lines": [
        {"id": "second", "audio_path": str(second), "duration": 3},
        {"id": "first", "audio_path": str(first), "duration": 2},
    ]}
    calls = []

    def join_audio(segments, output):
        calls.append(list(segments))
        output.touch()

    def run_ai(**kwargs):
        calls.append(kwargs)
        kwargs["output_path"].touch()

    profile = {"avatar_path": str(avatar), "resolved_engine": "musetalk", "batch_size": 4}
    with pytest.raises(RuntimeError, match="口型视频短于"):
        render_continuous_avatar(
            lines, timeline, profile, tmp_path, join_audio=join_audio, run_ai=run_ai,
            probe_video=lambda _path: 4.9,
        )
    calls.clear()

    track = render_continuous_avatar(
        lines, timeline, profile, tmp_path, join_audio=join_audio, run_ai=run_ai,
        probe_video=lambda _path: 5.32,
    )

    assert calls[0] == [(first, 2), (second, 3)]
    assert len(calls) == 2
    assert calls[1]["audio"] == track["audio_path"]
    assert calls[1]["engine"] == "musetalk"
    assert calls[1]["output_path"] == Path(track["path"])
    assert track["narration_seconds"] == pytest.approx(5.2)
    assert track["video_seconds"] == pytest.approx(5.32)


def test_joined_audio_uses_exact_slots_and_silent_gaps(tmp_path):
    from services.premium_video.avatar import production_join_audio
    from src.utils.ffmpeg_bin import resolve_ffmpeg_exe

    ffmpeg = resolve_ffmpeg_exe()
    if not Path(ffmpeg).is_file() and not shutil.which(ffmpeg):
        pytest.skip("FFmpeg is required to verify audio timestamps")
    first, second, joined = (tmp_path / name for name in ("first.wav", "second.wav", "joined.wav"))
    for source, amplitude in ((first, 5200), (second, -5200)):
        with wave.open(str(source), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(struct.pack("<h", amplitude) * 1600)

    production_join_audio([(first, 0.15), (second, 0.08)], joined)

    with wave.open(str(joined), "rb") as wav:
        rate = wav.getframerate()
        assert wav.getnchannels() == 1
        frames = wav.readframes(wav.getnframes())
    samples = struct.unpack(f"<{len(frames) // 2}h", frames)
    assert samples[round(0.04 * rate)] > 5000
    assert samples[round(0.13 * rate)] == 0
    assert not any(samples[round(0.15 * rate):round(0.35 * rate)])
    assert samples[round(0.39 * rate)] < -5000
    assert not any(samples[round(0.43 * rate):])
    assert len(samples) >= round(0.53 * rate)


def test_legacy_avatar_invalidation_keeps_audio_and_removes_cached_continuous_track():
    from services.premium_video.jobs import narration_input_signature, update_plan

    old = {"production_mode": "digital_human_news", "lines": [
        {"id": "a", "text": "前一句", "on_camera": True},
        {"id": "b", "text": "后一句", "on_camera": False},
    ]}
    job = SimpleNamespace(
        plan_json=json.dumps(old),
        timeline_json=json.dumps({
            "lines": [{"id": "a", "audio_path": "voice.wav", "avatar_path": "old.mp4"}],
            "avatar": {"path": "old-track.mp4"},
            "narration_sig": narration_input_signature(old),
        }),
        stage="render", video_path="finished.mp4", status="ready", qa_json="{}",
    )

    update_plan(job, old)

    assert all(row["on_camera"] is True for row in json.loads(job.plan_json)["lines"])
    timeline = json.loads(job.timeline_json)
    assert timeline["lines"][0]["audio_path"] == "voice.wav"
    assert not timeline["lines"][0].get("avatar_path")
    assert "avatar" not in timeline
    assert job.stage == "avatar"


def test_probe_failure_is_reported_in_the_digital_avatar_stage(monkeypatch):
    import services.premium_video.avatar as avatar

    job = SimpleNamespace(
        profile_id="host", stage="narration", error="", timeline_json="{}",
        plan_json=json.dumps({"production_mode": "digital_human_news", "profile_id": "host"}),
    )
    profile = SimpleNamespace(
        id="host", test_status="passed", avatar_kind="video", avatar_path="face.mp4",
        engine="musetalk", resolved_engine="musetalk", batch_size=4, use_super_resolution=False,
    )

    def failed_probe(*_args):
        raise subprocess.CalledProcessError(1, "ffprobe", stderr="video stream could not be read")

    monkeypatch.setattr(avatar, "_run_full_news_avatar", failed_probe)
    avatar.apply_avatar(SimpleNamespace(get=lambda *_args: profile), job)

    assert job.stage == "avatar"
    assert "video stream could not be read" in job.error
