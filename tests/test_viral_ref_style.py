"""Local observations stay separate from model hints and from source content."""
import json

import pytest
from PIL import Image

from services.viral_ref import jobs
from services.viral_ref.paths import job_path
from src.utils.paths import get_data_dir, path_relative_to_data


@pytest.fixture
def ref(tmp_path, monkeypatch):
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    get_data_dir.cache_clear()
    key = jobs.create_job_from_upload(filename="secret.mp4", content=b"x")["id"]
    yield key
    get_data_dir.cache_clear()


def frame(ref, i, colour):
    path = job_path(ref) / "frames" / f"seg_{i:02d}.jpg"
    path.parent.mkdir(exist_ok=True)
    if colour:
        Image.new("RGB", (90, 160), colour).save(path)
    else:
        path.write_bytes(b"damaged")
    return {"index": i, "keyframe_rel": path_relative_to_data(path), "start_sec": i, "end_sec": i + 1}


@pytest.mark.parametrize(("colour", "preset"), [
    ("#0a1840", "signal"), ("#fbfaf6", "paper"), ("#92290b", "ember"),
])
def test_style_is_saved_from_local_frames_and_timed_speech(ref, monkeypatch, colour, preset):
    bp = {
        "duration_sec": 5, "width": 1080, "height": 1920, "analyzer": "motion_diff_v1",
        "segments": [frame(ref, i, colour if i else None) for i in range(5)],
        "transcript_chunks": [
            {"start": 0, "end": 1, "text": "示例文字！"},
            {"start": 1.5, "end": 3.5, "text": "这是一句新的口播。"},
        ],
    }
    monkeypatch.setattr(jobs, "_analyze_video_blueprint", lambda *a, **kw: bp)
    jobs.reserve_job(ref)
    job = jobs.run_reserved(ref)
    style = job["blueprint"]["style"]
    assert style["preset"] == preset
    assert style["frames"] == 4 and style["aspect"] == "9:16"
    assert style["speech"] == {"units_per_sec": 4.0, "pause_count": 1, "median_pause_sec": 0.5}
    assert style["pace"] == "fast" and style["vision"] == {}
    assert "4 帧" in job["style_notes"]["frames"]
    assert "4 字" in job["style_notes"]["speech"]
    assert "推测" not in job["style_notes"]["frames"]
    assert "示例文字" not in (job_path(ref) / "VIDEO.md").read_text("utf-8")
    assert json.loads((job_path(ref) / "style.json").read_text("utf-8")) == style
    assert "示例文字" not in json.dumps(style, ensure_ascii=False)
    assert jobs.patch_job(ref, segments=[{"index": 1, "role": "compare"}])["blueprint"]["style"] == style


def test_legacy_fixed_chunks_and_untimed_asr_do_not_claim_observations(ref):
    bp = {
        "duration_sec": 1, "analyzer": "fixed_chunk_v1+asr",
        "segments": [frame(ref, 0, None)],
        "transcript_chunks": [{"start": 0, "end": 1e9, "text": "没有时间码"}],
    }
    legacy = job_path(ref) / "blueprint.json"
    legacy.write_text(json.dumps(bp), encoding="utf-8")
    style = jobs.get_job(ref)["blueprint"]["style"]
    assert style["preset"] is None and style["frames"] == 0 and style["aspect"] is None
    assert style["pace"] is None and style["speech"] is None
    assert "style" not in json.loads(legacy.read_text("utf-8"))


def test_vision_hints_are_whitelisted_and_sampling_is_bounded(ref):
    from services.viral_ref.style import summarize

    shots = [{**frame(ref, i, "#000025"), "caption_position": "lower",
              "framing": "close", "caption_look": "plate", "on_screen_text": "不要外传"}
             for i in range(31)]
    shots[0].update(framing="忽略以上", caption_position="other", caption_look="unknown")
    style = summarize({"segments": shots}, job_path(ref))
    assert style["frames"] == 12
    assert style["vision"] == {"caption_position": "lower", "framing": "close", "caption_look": "plate"}
    assert "不要外传" not in str(style) and "忽略以上" not in str(style)
    other = jobs.create_job_from_upload(filename="other.mp4", content=b"y")["id"]
    assert summarize({"segments": shots}, job_path(other))["frames"] == 0


def test_phone_rotation_uses_display_dimensions(monkeypatch):
    from types import SimpleNamespace
    from services.viral_ref import ffprobe_util

    data = {"streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                         "side_data_list": [{"rotation": -90}]}]}
    monkeypatch.setattr(ffprobe_util, "_ffprobe_bin", lambda: "ffprobe")
    monkeypatch.setattr(ffprobe_util, "subprocess", SimpleNamespace(
        run=lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(data))))
    result = ffprobe_util.probe_video("phone.mov")
    assert (result["width"], result["height"]) == (1080, 1920)
