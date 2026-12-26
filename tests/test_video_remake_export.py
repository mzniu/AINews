"""Opt-in real desktop renderer smoke test. All media and database rows are local fixtures."""
import hashlib
import json
import os
import subprocess
import wave
from array import array
from pathlib import Path

import pytest
from PIL import Image

from services.premium_video import avatar, narration, qa, render_props
from services.viral_ref import jobs as viral, paths
from src.db.models.premium_video import PresenterProfile
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
from tests.test_video_remake import create, read, source, studio
from tests.test_video_remake_edit import edit, save
from tests.test_video_remake_library import upload
from tests.test_video_remake_production import run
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


@pytest.mark.skipif(os.getenv("AINEWS_REAL_REMAKE") != "1", reason="requires a desktop Remotion installation")
def test_mixed_tutorial_from_source_to_confirmed_export(studio, tmp_path, monkeypatch):
    """Only TTS and facial synthesis are substitutes. Exercise actual API, two renders and QA."""
    client, factory, ref = studio
    ffmpeg = resolve_ffmpeg_exe()

    def generate(target, *args):
        subprocess.run([ffmpeg, "-v", "error", "-y", *args, str(target)], check=True)

    src = paths.job_video_path(ref["id"])
    generate(src, "-f", "lavfi", "-i", "color=blue:s=320x180:d=25:r=24",
             "-f", "lavfi", "-i", "sine=frequency=1200:duration=25", "-c:a", "aac")
    meta_path = paths.job_meta_path(ref["id"])
    viral._write_json(meta_path, {**viral._read_json(meta_path), "sha256": hashlib.sha256(src.read_bytes()).hexdigest()})
    host = tmp_path / "portrait.png"
    Image.new("RGB", (180, 320), "red").save(host)
    with factory() as db:
        profile = db.get(PresenterProfile, "host")
        profile.avatar_kind, profile.avatar_path = "image", str(host)
        db.commit()
    url = create(studio, profile_id="host", rights={"basis": "owned", "picture": True, "start_sec": 4, "end_sec": 13})
    clip = client.post(url + "/remake/extract",
                       json={"version": 1, "kind": "video", "start_sec": 4, "end_sec": 13}).json()["asset"]
    src.unlink()
    recording = tmp_path / "new.mp4"
    generate(recording, "-f", "lavfi", "-i", "color=yellow:s=320x180:d=5:r=24",
             "-f", "lavfi", "-i", "sine=frequency=1600:duration=5", "-c:a", "aac")
    replacement = upload(client, url, recording.name, recording.read_bytes())
    photo = tmp_path / "case.png"
    Image.new("RGB", (180, 320), "magenta").save(photo)
    case = upload(client, url, photo.name, photo.read_bytes())
    data = edit(client, url)
    data["strict_duration"] = True
    lines = data["lines"]
    lines.insert(3, {"id": "new-case", "role": "扩充", "source_note": "本次提供的案例截图"})
    for line, text in zip(lines, ("看效果。", "打开演示界面。", "新版换了位置。", "这是我的案例。", "保存就好了。")):
        line["text"] = text
    for line, asset, layout in zip(lines[1:4], (clip, replacement, case), ("hidden", "pip", "hidden")):
        line["shots"] = [{"kind": "asset", "asset_id": asset["id"], "presenter": layout, "position": "left"}]
    save(client, url, data)
    durations = iter([3.8, 8.8, 4.8, 1.8, 5])
    colors = iter(["red", "lime", "cyan"])

    def speak(text, voice):
        duration = next(durations)
        sound = tmp_path / (str(duration) + ".wav")
        generate(sound, "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}:sample_rate=48000")
        return {"audio_path": str(sound), "duration": duration}

    def host_video(*, audio, output_path, **_):
        with wave.open(audio, "rb") as track:
            duration = track.getnframes() / track.getframerate()
        generate(output_path, "-f", "lavfi", "-i", f"color={next(colors)}:s=180x320:d={duration}:r=24")

    monkeypatch.setattr(narration, "production_backends",
                        lambda rate: {"preset_tts": speak, "clone_tts": None, "transcribe": None})
    monkeypatch.setattr(avatar, "production_run_ai", host_video)
    run(client, url, "preview")
    sample = read(client, url)[0]["remake"]
    assert sample["regional_parts"] == 3 and sample["duration_sec"] == 25
    run(client, url, "export", preview_id=sample["preview_id"], regional=True)
    work = read(client, url)[0]
    report = json.loads(work["qa_json"])
    manifest = report["remake"]
    assert report["releaseReady"] and work["status"] == "ready", report
    assert manifest["direct_use"] == {"audio": 0, "image": 0, "video": 1, "script": 0}
    assert manifest["on_camera_ratio"] == .56 and len(manifest["used_assets"]) == 3
    assert [s["shots"][0]["from_frame"] for s in manifest["lines"]] == [0, 96, 312, 432, 480]
    cut = qa.cut_file(work["id"])
    info = qa._production_probe(str(cut))
    assert info["audio_streams"] == 1 and info["duration"] == pytest.approx(25, abs=1/24)
    print("Mixed tutorial", info, manifest["lip_sync"], manifest["direct_use"])
    # Check the last frame before and first frame after every handoff, at screen center.
    pixels = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(cut), "-vf",
                                      "select='eq(n,95)+eq(n,96)+eq(n,311)+eq(n,312)+eq(n,431)+eq(n,432)+eq(n,479)+eq(n,480)',"
                                      "crop=32:32:500:900,scale=1:1", "-fps_mode", "passthrough", "-pix_fmt", "rgb24",
                                      "-f", "rawvideo", "-"])
    channels = [tuple(v > 160 for v in rgb) for rgb in zip(pixels[::3], pixels[1::3], pixels[2::3])]
    assert channels == [(1, 0, 0), *((0, 0, 1),)*2, *((1, 1, 0),)*2, *((1, 0, 1),)*2, (0, 1, 1)], channels
    # A single audio stream can still contain unwanted sound. Both recordings have distinct tones.
    for second in ("6", "15"):
        pcm = array("h", subprocess.check_output([ffmpeg, "-v", "error", "-ss", second, "-i", str(cut), "-t", "0.5",
                                                  "-ar", "48000", "-ac", "1", "-f", "s16le", "-"]))
        crossings = sum((a < 0) != (b < 0) for a, b in zip(pcm, pcm[1:]))
        assert crossings == pytest.approx(440, abs=5)
