"""Optional retakes must keep all joins off camera and reuse only verified matching speech."""
import hashlib
import json
import subprocess
import wave
from pathlib import Path

import pytest

from services.premium_video import avatar, remake, remake_production
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe, resolve_ffprobe_exe
from tests.test_video_remake import read, source, studio
from tests.test_video_remake_edit import edit, save
from tests.test_video_remake_production import production, run
from tests.test_video_remake_versions import fork

probe = avatar.production_probe_video
join = avatar.production_join_audio


def test_only_cut_inside_actual_gaps_between_visible_sections():
    from services.premium_video.remake_regions import safe_cuts

    plan = {"lines": [{"id": "a"}, {"id": "b"}]}
    pack = {"cutaways": {"a": {"shots": [{"presenter": "hidden"}, {"presenter": "pip"},
                                         {"presenter": "hidden"}]},
                          "b": {"shots": [{"presenter": "hidden"}, {"presenter": "hidden"}]}}}
    clock = [[{"from_frame": 0, "frames": 72}, {"from_frame": 72, "frames": 72},
              {"from_frame": 144, "frames": 14}],
             [{"from_frame": 158, "frames": 88, "return_frames": 76},
              {"from_frame": 246, "frames": 50}]]
    # Adjacent hidden intervals combine, a depleted video shows the presenter again.
    assert safe_cuts(plan, pack, clock) == [157]
    clock[1][0]["return_frames"] = 79
    assert not safe_cuts(plan, pack, clock)
    clock[1][0]["return_frames"] = 0
    assert not safe_cuts(plan, pack, clock)
    assert not safe_cuts(plan, pack, None)
    assert not safe_cuts(plan, pack, clock[:1])


@pytest.fixture
def regions(production, monkeypatch, tmp_path):
    client, _, url, _ = production
    draft = edit(client, url)
    draft["lines"][1]["shots"][0]["presenter"] = "hidden"
    save(client, url, draft)
    runs = []

    def lips(*, audio, output_path, **kwargs):
        with wave.open(audio, "rb") as wav:
            frames = wav.getnframes() // 2000
        runs.append(frames)
        color = "red" if len(runs) == 1 else "blue"
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i",
                        f"color={color}:s=96x128:r=24", "-frames:v", str(frames), "-pix_fmt", "yuv420p",
                        str(output_path)], check=True)
        return str(output_path)

    def speak(text, voice):
        path = tmp_path / (hashlib.sha256(text.encode()).hexdigest() + ".wav")
        amplitude = hashlib.sha256(text.encode()).digest()[:2]
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            out.writeframes(amplitude * round(6.1 * 48000))
        return {"audio_path": str(path), "duration": 6.1}

    monkeypatch.setattr(remake_production.narration, "production_backends",
                        lambda rate: {"preset_tts": speak, "clone_tts": None, "transcribe": None})
    monkeypatch.setattr(avatar, "production_join_audio", join)
    monkeypatch.setattr(avatar, "production_run_ai", lips)
    monkeypatch.setattr(avatar, "production_probe_video", probe)
    return client, url, runs


def export(client, url, regional=True):
    run(client, url, "preview")
    state = read(client, url)[0]["remake"]
    run(client, url, "export", preview_id=state["preview_id"], regional=regional)
    return read(client, url)[0]


def test_continuous_clock_and_local_retake_across_editions(regions):
    client, url, runs = regions
    work = export(client, url)
    assert work["remake"]["regional_parts"] == 2 and work["remake"]["avatar_ready"]
    track = json.loads(work["timeline_json"])["avatar"]
    # 151 + (302 - 151) // 2 lies deep inside the hidden section.
    assert track["regions"]["cuts"] == [226] and len(runs) == 2
    assert json.loads(work["qa_json"])["remake"]["lip_sync"] == {"mode": "regional", "parts": 2, "reused": 0}
    assert probe(track["path"]) == pytest.approx(25)
    streams = subprocess.check_output([resolve_ffprobe_exe(), "-v", "error", "-show_entries",
                                       "stream=codec_type,nb_frames,avg_frame_rate", "-of", "json", track["path"]])
    assert json.loads(streams)["streams"] == [{"codec_type": "video", "nb_frames": "600", "avg_frame_rate": "24/1"}]
    pixels = subprocess.check_output([resolve_ffmpeg_exe(), "-v", "error", "-i", track["path"], "-vf",
                                      "scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
    assert len(pixels) == 600 * 3
    assert all(pixels[i*3] > 200 for i in range(226))
    assert all(pixels[i*3+2] > 200 for i in range(226, 600))
    child = fork(client, url)
    client.delete(url).raise_for_status()
    draft = edit(client, child)
    draft["lines"][-1]["text"] = "换一个收尾。"
    save(client, child, draft)
    other = export(client, child)
    assert json.loads(other["qa_json"])["remake"]["lip_sync"]["reused"] == 1
    assert len(runs) == 3 and runs[2] == runs[1]


@pytest.mark.parametrize("show_presenter", [True, False])
def test_disallow_old_seam_when_visible_or_regional_not_enabled(regions, show_presenter):
    client, url, runs = regions
    export(client, url)
    child = fork(client, url)
    if show_presenter:
        draft = edit(client, child)
        draft["lines"][1]["shots"][0]["presenter"] = "pip"
        save(client, child, draft)
    work = export(client, child, regional=show_presenter)
    assert len(runs) == 3 and runs[-1] > 600
    assert "regions" not in json.loads(work["timeline_json"])["avatar"]
    assert json.loads(work["qa_json"])["remake"]["lip_sync"]["mode"] == "continuous"


def test_failed_second_run_and_corrupt_cache_recover_independently(regions, monkeypatch):
    client, url, runs = regions
    run(client, url, "preview")
    state = read(client, url)[0]["remake"]
    original = avatar.production_run_ai

    def fail_after_first(**kwargs):
        if runs:
            raise RuntimeError("中断")
        return original(**kwargs)

    with monkeypatch.context() as m:
        m.setattr(avatar, "production_run_ai", fail_after_first)
        run(client, url, "export", 400, preview_id=state["preview_id"], regional=True)
    assert len(runs) == 1
    assert not read(client, url)[0]["remake"]["avatar_ready"]
    run(client, url, "export", preview_id=state["preview_id"], regional=True)
    assert len(runs) == 2
    copy = fork(client, url)
    folder = remake.private_folder(copy.split("/")[-1]) / "regions"
    assert len(list(folder.glob("*.mp4"))) == 2
    next(folder.glob("*.mp4")).write_bytes(b"broken")
    track = json.loads(read(client, copy)[0]["timeline_json"])["avatar"]
    Path(track["path"]).unlink()
    work = export(client, copy)
    assert len(runs) == 3 and json.loads(work["qa_json"])["remake"]["lip_sync"]["reused"] == 1
