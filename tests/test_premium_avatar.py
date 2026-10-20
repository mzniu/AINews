from services.premium_video.avatar import render_avatar_lines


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
