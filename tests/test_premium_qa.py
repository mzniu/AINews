from types import SimpleNamespace

from services.premium_video.qa import apply_assessment, assess


def _probe():
    return {"width": 1080, "height": 1920, "fps": 24, "duration": 40}


def test_silence_marks_qa_failed_and_keeps_path():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: True,
        loudness=lambda _path: -16,
    )
    assert result["ok"] is False
    assert "静音" in result["errors"][0]
    job = SimpleNamespace(video_path="/clip.mp4", qa_json="", status="active")
    apply_assessment(job, result)
    assert job.status == "qa_failed"
    assert job.video_path == "/clip.mp4"


def test_loudness_offset_is_only_a_warning():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -20,
    )
    assert result["ok"] is True
    assert result["warnings"]


def test_ready_when_the_picture_and_duration_match():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -16,
    )
    job = SimpleNamespace(video_path="/clip.mp4", qa_json="", status="active")
    apply_assessment(job, result)
    assert job.status == "ready"
    assert job.video_path == "/clip.mp4"
