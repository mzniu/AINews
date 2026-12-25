from services.premium_video.audio_mix import build_bgm_volume_curve


def _volume_at(curve, frame):
    frames = curve["frames"]
    volumes = curve["volumes"]
    if frame <= frames[0]:
        return volumes[0]
    for index, right in enumerate(frames[1:], start=1):
        if frame <= right:
            left = frames[index - 1]
            ratio = (frame - left) / max(1, right - left)
            return volumes[index - 1] + ratio * (volumes[index] - volumes[index - 1])
    return volumes[-1]


def test_music_is_ducked_while_voice_is_active_and_fades_at_both_ends():
    curve = build_bgm_volume_curve(
        [{"start": 1, "duration": 2, "audio_path": "voice.mp3"}],
        duration=5,
        fps=24,
    )

    assert _volume_at(curve, 0) == 0
    assert _volume_at(curve, 24) < _volume_at(curve, 12)
    assert _volume_at(curve, 48) < _volume_at(curve, 96)
    assert _volume_at(curve, 120) == 0


def test_short_pause_between_lines_does_not_raise_music_between_phrases():
    curve = build_bgm_volume_curve(
        [
            {"start": 0, "duration": 2, "audio_path": "one.mp3"},
            {"start": 2.2, "duration": 2, "audio_path": "two.mp3"},
        ],
        duration=5,
        fps=24,
    )

    assert _volume_at(curve, 50) < 0.15


def test_missing_audio_keeps_music_at_bed_level_and_invalid_intervals_are_ignored():
    curve = build_bgm_volume_curve(
        [
            {"start": 1, "duration": 2},
            {"start": -2, "duration": 3, "audio_path": "bad.mp3"},
            {"start": 4, "duration": -1, "audio_path": "bad-too.mp3"},
        ],
        duration=4,
        fps=24,
    )

    assert len(curve["frames"]) >= 2
    assert _volume_at(curve, 48) > 0
    assert _volume_at(curve, 48) < 0.3


def test_empty_duration_returns_a_silent_curve():
    assert build_bgm_volume_curve([], duration=0, fps=24) == {"frames": [0], "volumes": [0.0]}
