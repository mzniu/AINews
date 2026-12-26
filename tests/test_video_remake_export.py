"""Opt-in real desktop renderer smoke test. All media and database rows are local fixtures."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from services.premium_video import qa, render_props
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
from tests.test_video_remake_render import timed_work


@pytest.mark.skipif(os.getenv("AINEWS_REAL_REMAKE") != "1", reason="requires a desktop Remotion installation")
def test_export_clock_and_reentry(tmp_path, monkeypatch):
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path)
    job = timed_work(tmp_path)
    ffmpeg = resolve_ffmpeg_exe()
    media = tmp_path / "track.mp4"
    audio = tmp_path / "voice.wav"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=180x320:d=13:r=24",
                    "-f", "lavfi", "-i", "color=blue:s=180x320:d=7:r=24", "-f", "lavfi", "-i",
                    "color=green:s=180x320:d=6:r=24", "-filter_complex", "concat=n=3:v=1:a=0",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(media)], check=True)
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=25",
                    str(audio)], check=True)
    timeline = json.loads(job.timeline_json)
    timeline["avatar"]["audio_path"] = str(audio)
    job.timeline_json = json.dumps(timeline)
    props = render_props.build_remake_props(job)
    sample = render_props.build_remake_props(job, preview={"path": str(media), "audio_path": str(audio)})
    preview = tmp_path / "preview.mp4"
    render_props.render_narrated_cut(sample, preview, project_dir=Path("remotion").resolve())
    qa.normalize_render_loudness(preview, -16, voice_track=str(audio), seconds=25)
    info = qa._production_probe(str(preview))
    assert info["duration"] == pytest.approx(25, abs=1/24)
    assert (info["width"], info["height"]) == (360, 640)
    qa.apply_render(None, job)
    info = qa._production_probe(job.video_path)
    result = json.loads(job.qa_json)
    print("Rendered", info, result, job.video_path)
    assert result["releaseReady"], result
    assert info["duration"] == pytest.approx(props["duration"], abs=1/24)
    assert info["audio_streams"] == 1
    # Red before the first switch, dark card, blue in the left window, then green full-frame.
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", job.video_path, "-vf",
                          "select='eq(n,95)+eq(n,96)+eq(n,311)+eq(n,312)+eq(n,395)+eq(n,396)+eq(n,479)+eq(n,480)',"
                          "crop=32:32:120:220,scale=1:1", "-fps_mode", "passthrough", "-pix_fmt", "rgb24",
                          "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    pixels = list(zip(raw[::3], raw[1::3], raw[2::3]))
    assert len(pixels) == 8 and pixels[0][0] > 220
    assert all(max(pixels[i]) < 80 for i in (1, 2, 5, 6)), pixels
    assert pixels[3][2] > 220 and pixels[4][2] > 220 and pixels[7][1] > 100, pixels
