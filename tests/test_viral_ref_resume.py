"""Interrupted analysis must not commit half a result or repeat billable work."""
import json
from collections import Counter
from types import SimpleNamespace

import pytest

from services.viral_ref import analyze, jobs, understand
from services.viral_ref.paths import job_meta_path, job_video_path
from services.viral_ref.settings import load_viral_ref_settings
from src.utils.paths import get_data_dir, resolve_local_asset_path


@pytest.fixture()
def video(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()
    job_id = jobs.create_job_from_upload(filename="video.mp4", content=b"original")["id"]
    calls = Counter()

    def cut(*args, **kwargs):
        calls["cut"] += 1
        return [1, 2]

    def frame(cmd, **kwargs):
        from pathlib import Path
        calls["frame"] += 1
        Path(cmd[-1]).write_bytes(f"jpg {calls['frame']}".encode())
        if calls["frame"] == calls["stop_frame"]:
            jobs.cancel_job(job_id)
        return SimpleNamespace(returncode=0)

    def asr(_):
        calls["asr"] += 1
        return [{"start": 0, "end": 1, "text": "口播"}]

    def describe(client, profile, path):
        calls["vision"] += 1
        if calls["vision"] == calls["stop_vision"]:
            jobs.cancel_job(job_id)
        return {"visual_type": "screen", "visual_intent": path.name}

    monkeypatch.setattr(analyze, "probe_video", lambda _: dict(width=180, height=320, duration_sec=3))
    monkeypatch.setattr(analyze, "detect_motion_cuts", cut)
    monkeypatch.setattr(analyze, "_ffmpeg_bin", lambda: "test-ffmpeg")
    monkeypatch.setattr(analyze, "subprocess", SimpleNamespace(run=frame))
    monkeypatch.setattr(understand, "transcribe_video", asr)
    monkeypatch.setattr(understand, "_describe_one_frame", describe)
    monkeypatch.setattr("services.model_config.registry.get_vision_client", lambda: (object(), {"model": "fake"}))
    yield job_id, calls
    get_data_dir.cache_clear()
    load_viral_ref_settings.cache_clear()


def _run(job_id, vision=False, **options):
    jobs.reserve_job(job_id)
    return jobs.run_reserved(job_id, local_only=not vision, **options)


def test_cancel_during_extraction_resumes_after_restart(video, monkeypatch):
    job_id, calls = video
    calls["stop_frame"] = 1
    interrupted = _run(job_id)
    assert calls["frame"] == 1 and not calls["asr"]
    assert interrupted["can_resume"] and interrupted["blueprint"] is None
    # Simulate a hard exit while a retry is queued.
    jobs.reserve_job(job_id)
    monkeypatch.setattr(jobs, "_SESSION", "new-process")
    assert jobs.get_job(job_id)["can_resume"]
    result = _run(job_id)
    assert result["status"] == "analyzed" and not result["can_resume"]
    assert result["blueprint_revision"] == 1
    assert calls["cut"] == 1 and calls["frame"] == 3 and calls["asr"] == 1
    assert not calls["vision"]


@pytest.mark.parametrize("continue_vision", [False, True])
def test_one_cancelled_vision_call_is_reused_only_with_consent(video, continue_vision):
    job_id, calls = video
    calls["stop_vision"] = 1
    paused = _run(job_id, vision=True)
    assert calls["vision"] == 1 and paused["can_resume"]
    assert paused["blueprint_revision"] == 0
    resumed = _run(job_id, vision=continue_vision)
    assert resumed["status"] == "analyzed" and resumed["blueprint_revision"] == 1
    assert calls["cut"] == 1 and calls["asr"] == 1 and calls["frame"] == 3
    assert calls["vision"] == (3 if continue_vision else 1)
    segments = resumed["blueprint"]["segments"]
    assert segments[0]["transcript"] == "口播"
    assert all(bool(s.get("visual_intent")) == continue_vision for s in segments)


@pytest.mark.parametrize("change", ["source", "restart", "corrupt", "settings"])
def test_stale_and_unreadable_checkpoints_fall_back_to_fresh_analysis(video, change):
    job_id, calls = video
    calls["stop_vision"] = 1
    _run(job_id, vision=True)
    if change == "source":
        job_video_path(job_id).write_bytes(b"modified")
    if change == "corrupt":
        (job_meta_path(job_id).parent / "checkpoint.json").write_bytes(b"\xff")
    if change == "settings":
        load_viral_ref_settings()["analyze"]["motion_diff_thresh"] = 88
    result = _run(job_id, resume=change != "restart")
    assert result["status"] == "analyzed"
    assert calls["cut"] == 2 and calls["asr"] == 2 and calls["frame"] == 6


@pytest.mark.parametrize("field", ["frames", "segments", "thumbnail", "vision", "chunks", "timing"])
def test_unusable_progress_is_never_advertised_or_replayed(video, field):
    job_id, calls = video
    calls["stop_vision"] = 1
    _run(job_id, vision=True)
    checkpoint = job_meta_path(job_id).parent / "checkpoint.json"
    state = json.loads(checkpoint.read_text("utf-8"))
    if field == "frames":
        state["frames"] = [{}]
    elif field == "segments":
        state["blueprint"]["segments"][0] = None
    elif field == "thumbnail":
        state["blueprint"]["segments"][0]["keyframe_rel"] = "outside.png"
    elif field == "vision":
        state["vision"]["0"] = {"index": 7}
    elif field == "chunks":
        state["chunks"] = [{"start": "bad"}]
    else:
        state["blueprint"]["segments"][0]["end_sec"] = -1
    checkpoint.write_text(json.dumps(state), encoding="utf-8")
    assert not jobs.get_job(job_id)["can_resume"]
    result = _run(job_id, vision=True)
    assert result["status"] == "analyzed" and calls["cut"] == 2
    assert result["blueprint"]["segments"][0]["index"] == 0
    assert calls["vision"] == 4


def test_failed_retry_keeps_published_revision_and_regenerates_missing_frame(video):
    job_id, calls = video
    original = _run(job_id)
    previous = [resolve_local_asset_path(s["keyframe_rel"]) for s in original["blueprint"]["segments"]]
    content = [path.read_bytes() for path in previous]
    calls["stop_vision"] = 1
    interrupted = _run(job_id, vision=True)
    assert interrupted["blueprint"] == original["blueprint"]
    assert interrupted["blueprint_revision"] == 1 and interrupted["can_resume"]
    assert [path.read_bytes() for path in previous] == content
    staged = [p for p in job_video_path(job_id).parent.rglob("seg_02.jpg") if p not in previous]
    assert len(staged) == 1
    staged[0].unlink()
    done = _run(job_id, vision=True)
    assert done["blueprint_revision"] == 2
    assert calls["frame"] == 7
    assert calls["vision"] == 3
    assert not any(p.exists() for p in previous)
    assert all(resolve_local_asset_path(s["keyframe_rel"]).is_file() for s in done["blueprint"]["segments"])
