from __future__ import annotations

from pathlib import Path

import pytest

from services.viral_ref.analyze import build_blueprint


def test_build_blueprint_fixed_segments(tmp_path: Path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")

    monkeypatch.setattr(
        "services.viral_ref.analyze.probe_video",
        lambda _p: {"duration_sec": 7.0, "width": 1080, "height": 1920, "fps": 30.0},
    )
    monkeypatch.setattr("services.viral_ref.analyze.detect_motion_cuts", lambda *_a, **_k: [])
    monkeypatch.setattr("services.viral_ref.analyze._detect_scene_cuts", lambda _v, _d: [])

    bp = build_blueprint(video)
    assert bp["duration_sec"] == 7.0
    assert bp["segment_count"] >= 2
    assert bp["segments"][0]["role"] == "hook"
    assert sum(s["duration_sec"] for s in bp["segments"]) == pytest.approx(7.0, abs=0.05)


def test_build_blueprint_scene_cuts(tmp_path: Path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")

    monkeypatch.setattr(
        "services.viral_ref.analyze.probe_video",
        lambda _p: {"duration_sec": 10.0, "width": 720, "height": 1280, "fps": 25.0},
    )
    monkeypatch.setattr("services.viral_ref.analyze.detect_motion_cuts", lambda *_a, **_k: [])
    monkeypatch.setattr("services.viral_ref.analyze._detect_scene_cuts", lambda _v, _d: [3.0, 6.5])

    bp = build_blueprint(video)
    assert len(bp["segments"]) == 3
    assert bp["segments"][0]["end_sec"] == 3.0
    assert bp["analyzer"] == "ffmpeg_scene_v1"


def test_build_blueprint_uses_motion_cuts(tmp_path: Path, monkeypatch):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake")

    monkeypatch.setattr(
        "services.viral_ref.analyze.probe_video",
        lambda _p: {"duration_sec": 9.0, "width": 720, "height": 1280, "fps": 30.0},
    )
    monkeypatch.setattr(
        "services.viral_ref.analyze.detect_motion_cuts",
        lambda *_a, **_k: [2.0, 5.0],
    )
    monkeypatch.setattr("services.viral_ref.analyze._extract_keyframes", lambda *_a, **_k: None)

    bp = build_blueprint(video)
    assert bp["analyzer"] == "motion_diff_v1"
    assert len(bp["segments"]) == 3
