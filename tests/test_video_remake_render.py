"""The whole presenter takes its clock from the new narration, including hidden shots."""
import json
from types import SimpleNamespace

import pytest

from services.premium_video import jobs, qa, render_props


def timed_work(tmp_path):
    durations = [3.8, 8.8, 6.8, 5]
    lines, timing, tracks = [], [], {}
    media = tmp_path / "track.mp4"
    media.write_bytes(b"track")
    for i, (duration, layout) in enumerate(zip(durations, ("full", "hidden", "pip", "full"))):
        line = {"id": f"p{i}", "text": f"新口播{i}", "visual": {"type": "avatar"}, "on_camera": True}
        from services.premium_video.cutaways import _line_key

        lines.append(line)
        timing.append({"id": line["id"], "duration": duration, "audio_path": str(media)})
        shots = [{"kind": "base", "presenter": layout, "position": "left", "weight": 1}]
        if layout == "pip":
            shots.append({"kind": "base", "presenter": "hidden", "position": "right", "weight": 1})
        tracks[line["id"]] = {"shots": shots, "line_key": _line_key(line)}
    plan = {"production_mode": "video_remake", "profile_id": "host", "lines": lines, "title": "演示",
            "target_sec": 25}
    pack = {"remake": {"sha256": "video", "revision": 2}, "cutaways": tracks}
    timeline = {"lines": timing, "narration_sig": jobs.narration_input_signature(plan),
                "avatar": {"path": str(media), "audio_path": str(media), "video_seconds": 26, "narration_seconds": 25}}
    return SimpleNamespace(id="demo", plan_json=json.dumps(plan), materials_json=json.dumps(pack),
                           timeline_json=json.dumps(timeline), status="active", stage="avatar", video_path="")


def test_remake_props_keep_single_clock_at_every_layout_change(tmp_path):
    job = timed_work(tmp_path)
    props = render_props.build_remake_props(job)
    assert (props["width"], props["height"], props["fps"], props["duration"]) == (1080, 1920, 24, 25)
    assert props["composition"] == "VideoRemake" and props["avatar_path"] and props["narration_path"]
    assert not props.get("bgm_path")
    assert [c["start"] for c in props["clips"]] == [0, 4, 13, 20]
    cuts = [shot for c in props["clips"] for shot in c["cutaways"]]
    assert [(s["from_frame"], s["presenter"]) for s in cuts] == [
        (0, "full"), (96, "hidden"), (312, "pip"), (396, "hidden"), (480, "full")]
    assert sum(s["frames"] for s in cuts) == 600
    assert cuts[2]["position"] == "left"
    assert all(not c.get("audio_path") and not c.get("avatar_path") for c in props["clips"])
    timeline = json.loads(job.timeline_json)
    del timeline["avatar"]
    job.timeline_json = json.dumps(timeline)
    with pytest.raises(RuntimeError, match="口型"):
        render_props.build_remake_props(job)
    sample = render_props.build_remake_props(job, preview={"path": "poster.png", "audio_path": "mix.wav"})
    assert sample["clips"] == props["clips"] and sample["preview"] and sample["avatar_path"] == "poster.png"


@pytest.mark.parametrize("seconds, strict, ready", [(25, False, True), (27, False, True),
                                                   (27, True, False), (25.02, True, True), (0, False, False)])
def test_target_is_specific_to_the_remake(seconds, strict, ready):
    info = {"width": 1080, "height": 1920, "fps": 24, "duration": seconds, "audio_streams": 1}
    check = lambda: qa.assess("file", probe=lambda _: info, silence=lambda _: False, loudness=lambda _: -16,
                              production_mode="video_remake", target_sec=25, strict_duration=strict)
    assert check()["releaseReady"] == ready
    for key in ("width", "height", "fps", "audio_streams"):
        old = info[key]
        info[key] = 0
        assert not check()["ok"]
        info[key] = old
    ordinary = qa.assess("file", probe=lambda _: info, silence=lambda _: False, loudness=lambda _: -16,
                         production_mode="digital_human_news")
    assert not ordinary["ok"] and "35" in str(ordinary["errors"])
