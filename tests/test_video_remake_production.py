import json
from pathlib import Path

import pytest
from PIL import Image

from services.premium_video import avatar, narration, qa, render_props
from src.db.models.premium_video import PremiumVideoJob, PresenterProfile
from tests.test_video_remake import create, read, source, studio
from tests.test_video_remake_assets import colored
from tests.test_video_remake_edit import edit, save


@pytest.fixture
def production(studio, monkeypatch, tmp_path):
    client, factory, _ = studio
    picture = tmp_path / "host.png"
    Image.new("RGB", (100, 200), "white").save(picture)
    with factory() as db:
        profile = db.get(PresenterProfile, "host")
        profile.avatar_kind, profile.avatar_path = "image", str(picture)
        db.commit()
    calls = []

    def speak(text, voice):
        calls.append("speak:" + text)
        path = tmp_path / f"{len(calls)}.mp3"
        path.write_bytes(text.encode())
        return {"audio_path": str(path), "duration": 6.1}

    def render(props, output, **kwargs):
        assert props["composition"] == "VideoRemake"
        assert props["duration"] == pytest.approx(25)
        assert Path(props["avatar_path"]).is_file() and Path(props["narration_path"]).is_file()
        assert not props.get("bgm_path")
        calls.append("preview" if props["preview"] else "render")
        Path(output).write_bytes(calls[-1].encode())

    def lips(**kwargs):
        calls.append("lips")
        Path(kwargs["output_path"]).write_bytes(b"lips")

    monkeypatch.setattr(narration, "production_backends",
                        lambda rate: {"preset_tts": speak, "clone_tts": None, "transcribe": None})
    monkeypatch.setattr(avatar, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr(avatar, "production_join_audio", lambda clips, output: output.write_bytes(b"joined"))
    monkeypatch.setattr(avatar, "production_run_ai", lips)
    monkeypatch.setattr(avatar, "production_probe_video", lambda _: 25.8)
    monkeypatch.setattr(qa, "render_narrated_cut", render)
    monkeypatch.setattr(render_props, "render_narrated_cut", render)
    monkeypatch.setattr(qa, "normalize_render_loudness", lambda *args, **kwargs: None)
    monkeypatch.setattr(qa, "_production_probe", lambda _: {
        "duration": 25, "width": 1080, "height": 1920, "fps": 24, "audio_streams": 1})
    monkeypatch.setattr(qa, "_production_silence", lambda _: False)
    monkeypatch.setattr(qa, "_production_loudness", lambda _: -16)
    url = create(studio, profile_id="host")
    draft = edit(client, url)
    for line in draft["lines"]:
        line["text"] = line["role"] + "讲解。"
    save(client, url, draft)
    return client, factory, url, calls


def run(client, url, action, expected=200, **kwargs):
    version = edit(client, url)["version"]
    response = client.post(url + "/remake/produce", json={"version": version, "action": action, **kwargs})
    assert response.status_code == expected, response.text
    return response.json()


def test_require_current_sample_before_export_reuse_voice_after_picture_change(production):
    client, factory, url, calls = production
    run(client, url, "export", 409)
    assert not calls
    run(client, url, "preview")
    assert calls[-1] == "preview" and calls.count("lips") == 0 and len(calls) == 5
    state = read(client, url)[0]["remake"]
    assert state["duration_sec"] == pytest.approx(25) and state["audio_ready"]
    assert client.get(state["preview_url"]).content == b"preview"
    draft = edit(client, url)
    draft["lines"][1]["shots"][0]["presenter"] = "hidden"
    save(client, url, draft)
    assert not read(client, url)[0]["remake"]["preview_url"]
    assert client.get(state["preview_url"]).status_code == 409
    run(client, url, "export", 409, preview_id=state["preview_id"])
    run(client, url, "preview")
    assert calls[4:] == ["preview", "preview"]
    state = read(client, url)[0]["remake"]
    run(client, url, "export", preview_id=state["preview_id"])
    work, plan, pack = read(client, url)
    assert calls[6:] == ["lips", "render"] and work["status"] == "ready"
    assert client.get(work["video_url"]).content == b"render"
    manifest = json.loads(work["qa_json"])["remake"]
    assert manifest["source_sha256"] == pack["remake"]["sha256"] and manifest["source_revision"] == 2
    assert manifest["rights"]["basis"] == "structure" and manifest["used_assets"] == []
    assert manifest["duration_sec"] == pytest.approx(25)
    assert manifest["lines"][1]["shots"][0]["presenter"] == "hidden"
    assert "原片字幕" not in str(manifest) and "audio_path" not in str(manifest)


def test_narrate_only_and_incremental_line_cache(production):
    client, factory, url, calls = production
    run(client, url, "narrate")
    assert len(calls) == 4 and not read(client, url)[0]["remake"]["preview_url"]
    draft = edit(client, url)
    draft["lines"][1]["text"] = "请看新版。"
    save(client, url, draft)
    run(client, url, "preview")
    assert calls[4:] == ["speak:请看新版。", "preview"]
    state = read(client, url)[0]["remake"]
    with factory() as db:
        db.get(PresenterProfile, "host").likeness_authorized = False
        db.commit()
    run(client, url, "export", 409, preview_id=state["preview_id"])
    assert "lips" not in calls


def test_radar_structure_only_can_finish_after_reference_removal(studio, production, tmp_path, monkeypatch):
    import subprocess
    from services.viral_ref import jobs as viral, understand
    from src.utils.ffmpeg_bin import find_ffmpeg_exe, find_ffprobe_exe, resolve_ffmpeg_exe
    from tests.test_video_remake_library import upload

    if not (find_ffmpeg_exe() and find_ffprobe_exe()):
        pytest.skip("requires FFmpeg")
    client, factory, _, _ = production
    original = tmp_path / "download.mp4"
    command = [resolve_ffmpeg_exe(), "-v", "error"]
    for color, seconds in (("black", 4), ("white", 9), ("blue", 7), ("yellow", 5)):
        command.extend(["-f", "lavfi", "-i", f"color={color}:s=128x72:d={seconds}:r=24"])
    subprocess.run([*command, "-filter_complex", "concat=n=4:v=1:a=0", "-c:v", "libx264",
                    str(original)], check=True)
    ref = viral.import_reference(original, title="课程参考", radar_key="demo-work")
    monkeypatch.setattr(understand, "transcribe_video", lambda path: [
        {"start": 5, "end": 10, "text": "原作讲解点击按钮，不能直接使用。"}])
    viral.reserve_job(ref["id"])
    result = viral.run_reserved(ref["id"], local_only=True)
    assert not result["error"] and "原作讲解" in str(result["blueprint"])
    url = create((client, factory, {"id": ref["id"], "revision": result["blueprint_revision"]}), profile_id="host")
    work, plan, pack = read(client, url)
    assert "原作讲解" not in str(work) and "keyframe_rel" not in str(pack)
    assert [s["start_sec"] for s in pack["remake"]["shots"]] == [0, 4, 13, 20]
    assert len(plan["lines"]) == 4 and plan["lines"][1]["role"] == "演示"
    viral.delete_job(ref["id"])
    original.unlink()
    assert client.get(url + "/remake/source").status_code == 409
    personal = tmp_path / "personal.png"
    Image.new("RGB", (96, 84), "purple").save(personal)
    item = upload(client, url, personal.name, personal.read_bytes())
    data = edit(client, url)
    for line in data["lines"]:
        line["text"] = "我的" + line["role"] + "。"
    data["lines"][1]["shots"] = [{"kind": "asset", "asset_id": item["id"], "presenter": "hidden"}]
    save(client, url, data)
    run(client, url, "preview")
    run(client, url, "export", preview_id=read(client, url)[0]["remake"]["preview_id"])
    result = json.loads(read(client, url)[0]["qa_json"])
    assert result["releaseReady"] and "原作讲解" not in str(result)
    assert result["remake"]["direct_use"] == {"audio": 0, "image": 0, "video": 0, "script": 0}
    assert [asset["id"] for asset in result["remake"]["used_assets"]] == [item["id"]]


def test_short_hidden_recording_returns_to_host_and_is_counted_by_frame(colored, production):
    from tests.test_video_remake_library import upload

    client, _, url, _ = production
    asset = upload(client, url, "short.mp4", colored[2].read_bytes())
    draft = edit(client, url)
    row = draft["lines"][1]["shots"][0]
    row.update(kind="asset", asset_id=asset["id"], presenter="hidden", trim_sec=.5)
    save(client, url, draft)
    run(client, url, "preview")
    work = read(client, url)[0]
    clock = json.loads(work["timeline_json"])["preview"]["clock"]
    shot = clock[1][0]
    assert shot["return_frames"] == shot["frames"] - 36
    assert sum(s["frames"] for line in clock for s in line) == 600
    run(client, url, "export", preview_id=work["remake"]["preview_id"])
    manifest = json.loads(read(client, url)[0]["qa_json"])["remake"]
    assert manifest["on_camera_ratio"] == .94
    assert manifest["lines"][1]["shots"][0]["return_frames"] == shot["return_frames"]


def test_modified_voice_or_preview_cannot_be_approved(production):
    client, _, url, calls = production
    run(client, url, "preview")
    job = read(client, url)[0]
    rows = json.loads(job["timeline_json"])["lines"]
    audio = Path(rows[0]["audio_path"])
    audio.write_bytes(b"changed")
    assert not read(client, url)[0]["remake"]["preview_id"]
    run(client, url, "export", 409, preview_id=job["remake"]["preview_id"])
    run(client, url, "preview")
    assert len([c for c in calls if c.startswith("speak")]) == 5
    latest = read(client, url)[0]["remake"]["preview_id"]
    (audio.parent.parent / "preview.mp4").write_bytes(b"unreviewed")
    assert not read(client, url)[0]["remake"]["preview_id"]
    run(client, url, "export", 409, preview_id=latest)
    assert "lips" not in calls


def test_duration_and_fact_conflicts_do_not_waste_avatar_work(production):
    client, _, url, calls = production
    draft = edit(client, url)
    draft.update(target_sec=20, strict_duration=True)
    draft["lines"][2]["text"] = "我的测试提高了50%。"
    save(client, url, draft)
    assert "50" in run(client, url, "preview", 409)["detail"]
    assert not calls
    draft = edit(client, url)
    draft["lines"][2]["source_note"] = "测量记录显示提高50%"
    save(client, url, draft)
    run(client, url, "preview")
    state = read(client, url)[0]["remake"]
    assert "20" in run(client, url, "export", 409, preview_id=state["preview_id"])["detail"]
    assert "lips" not in calls


def test_new_presenter_image_needs_fresh_preview_but_keeps_speech(production, tmp_path):
    client, _, url, calls = production
    run(client, url, "preview")
    old = read(client, url)[0]["remake"]
    Image.new("RGB", (100, 200), "blue").save(tmp_path / "host.png")
    state = read(client, url)[0]["remake"]
    assert state["audio_ready"] and not state["preview_id"]
    run(client, url, "export", 409, preview_id=old["preview_id"])
    run(client, url, "preview")
    assert len(calls) == 6 and calls[-1] == "preview"
    current = read(client, url)[0]["remake"]
    assert current["preview_id"] and current["preview_id"] != old["preview_id"]


@pytest.mark.parametrize("damage", ["path", "audio_path", ""])
def test_retry_checks_both_files_of_the_continuous_presenter(production, monkeypatch, damage):
    client, _, url, calls = production
    run(client, url, "preview")
    sample = read(client, url)[0]["remake"]["preview_id"]
    with monkeypatch.context() as m:
        m.setattr(qa, "render_narrated_cut", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("导出中断")))
        run(client, url, "export", 400, preview_id=sample)
    work = read(client, url)[0]
    assert work["remake"]["avatar_ready"] and calls.count("lips") == 1
    if damage:
        Path(json.loads(work["timeline_json"])["avatar"][damage]).write_bytes(b"changed")
        assert not read(client, url)[0]["remake"]["avatar_ready"]
    run(client, url, "export", preview_id=sample)
    assert calls.count("lips") == (2 if damage else 1)
    assert read(client, url)[0]["status"] == "ready"


def test_finished_remake_survives_profile_deletion(production):
    from services.premium_video.profiles import delete_profile

    client, factory, url, calls = production
    run(client, url, "preview")
    run(client, url, "export", preview_id=read(client, url)[0]["remake"]["preview_id"])
    original = read(client, url)[0]
    with factory() as db:
        delete_profile(db, "host")
        db.commit()
    work = read(client, url)[0]
    assert work["status"] == "ready" and work["qa_json"] == original["qa_json"]
    assert not work["remake"]["preview_id"]
    assert client.get(work["video_url"]).content == b"render"
