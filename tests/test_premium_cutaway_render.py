import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.premium_video import cutaways, render_props, remotion_workspace
from services.premium_video.cutaway_assets import asset_path
from services.premium_video.jobs import narration_input_signature
from tests.test_premium_cutaway_assets import picture
from tests.test_premium_render_props import _job


def make_job(tmp_path, monkeypatch, digital=False):
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path)
    plan = {"production_mode": "digital_human_news" if digital else "narrated_cut",
            "bgm": {"mode": "off"}, "lines": [
                {"id": key, "text": "我的口播", "visual": {"type": "card", "text": "卡片"}}
                for key in ["intro", "main"]
            ]}
    timeline = {"lines": [
        {"id": "intro", "duration": 1.11, "audio_path": "intro.wav"},
        {"id": "main", "duration": 4.37, "audio_path": "main.wav",
         "words": [{"text": "我的", "start": .1, "end": .5}]},
    ], "narration_sig": narration_input_signature(plan),
        "avatar": {"path": "avatar.mp4", "audio_path": "whole.wav"}}
    asset = {"kind": "video", "duration_sec": 1.5, "id": "c" * 32}
    path = asset_path("job", asset)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"test video")
    job = _job(plan=plan, timeline=timeline, materials={
        "cutaway_assets": [asset], "images": [{"id": "pic", "source_title": "现场图"}],
    })
    job.id = "job"
    job.stage = "render"
    job.status = "active"
    return job


def edit(job, shots):
    line = cutaways.editor_rows(job)[1]
    cutaways.save_edit(job, cutaways.CutawayEdit(line_id=line["id"], version=line["version"], shots=shots))


VIDEO = {"kind": "asset", "asset_id": "c" * 32, "trim_sec": .5, "weight": 2}
IMAGE = {"kind": "image", "image_id": "pic"}


@pytest.mark.parametrize("digital", [False, True])
def test_frame_coverage_and_speech_continuity(tmp_path, monkeypatch, digital):
    job = make_job(tmp_path, monkeypatch, digital)
    build = render_props.build_digital_human_news_props if digital else render_props.build_narrated_cut_props
    old = build(job)
    edit(job, [{"kind": "base"}, VIDEO, IMAGE])
    props = build(job)
    assert len(props["clips"]) == 2
    clip = props["clips"][1]
    shots = clip.pop("cutaways")
    assert props == old  # Includes word timing, gaps, audio and the continuous presenter.
    assert [s["visual"]["type"] for s in shots] == ["base", "video", "image"]
    fps = props["fps"]
    start = math.ceil(clip["start"] * fps)
    end = min(math.ceil((clip["start"] + clip["duration"]) * fps), math.floor(props["duration"] * fps + .5))
    assert [i for s in shots for i in range(s["from_frame"], s["from_frame"] + s["frames"])] == list(range(start, end))
    assert shots[1]["frames"] == pytest.approx((end - start) / 2, abs=1)
    assert shots[1]["visual"]["trim_frames"] == 12
    assert shots[1]["visual"]["source_frames"] == 36
    assert Path(shots[1]["visual"]["path"]).is_file()
    assert shots[2]["visual"]["source_label"] == "现场图"


def test_staging_resolves_library_image_once_and_never_passes_raw_filenames(tmp_path, monkeypatch):
    job = make_job(tmp_path, monkeypatch)
    edit(job, [IMAGE, VIDEO, IMAGE, VIDEO])
    props = render_props.build_narrated_cut_props(job)
    image = tmp_path / "图片 file.png"
    image.write_bytes(picture())
    db = SimpleNamespace(get=lambda _model, key: SimpleNamespace(local_path=str(image)) if key == "pic" else None)
    render_props.attach_image_paths(db, props)
    project = tmp_path / "project"
    staged = render_props._stage_for_render(props, project)
    paths = [row["visual"]["path"] for row in staged["clips"][1]["cutaways"]]
    assert paths[:2] == paths[2:] and len(set(paths)) == 2
    assert all(p.startswith("runtime/premium/") and (project / "public" / p).is_file() for p in paths)
    assert "图片" not in str(staged)
    image.unlink()
    with pytest.raises(RuntimeError, match="第 2 句.*镜头 1"):
        render_props._stage_for_render(props, project)


def test_trim_and_custom_or_incomplete_shots_fail_before_encoding(tmp_path, monkeypatch):
    job = make_job(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="起点"):
        edit(job, [{**VIDEO, "trim_sec": 1.5}])
    edit(job, [{"kind": "missing", "need": "需要演示"}])
    with pytest.raises(RuntimeError, match="需要演示"):
        render_props.build_narrated_cut_props(job)
    edit(job, [VIDEO])
    plan = json.loads(job.plan_json)
    plan["render"] = {"composition": "Custom", "props_path": "custom.json"}
    job.plan_json = json.dumps(plan)
    assert "自定义" in cutaways.render_issue(job)


def test_very_uneven_shots_get_one_frame_or_a_clear_error(tmp_path, monkeypatch):
    job = make_job(tmp_path, monkeypatch)
    edit(job, [{**VIDEO, "weight": .001}, IMAGE, {**VIDEO, "weight": 9999}])
    clip = render_props.build_narrated_cut_props(job)["clips"][1]
    assert all(s["frames"] >= 1 for s in clip["cutaways"])
    timeline = json.loads(job.timeline_json)
    timeline["lines"][1]["duration"] = .04
    job.timeline_json = json.dumps(timeline)
    with pytest.raises(RuntimeError, match="镜头过多"):
        render_props.build_narrated_cut_props(job)


def test_last_insert_occupies_a_real_output_frame_when_metadata_rounds_down(tmp_path, monkeypatch):
    job = make_job(tmp_path, monkeypatch)
    edit(job, [{"kind": "base", "weight": 10000}, {**VIDEO, "weight": .01}])
    props = render_props.build_narrated_cut_props(job)
    last = props["clips"][-1]["cutaways"][-1]
    assert last["frames"] == 1
    assert last["from_frame"] == math.floor(props["duration"] * props["fps"] + .5) - 1


@pytest.mark.parametrize("result", ["success", "error", "interrupted", "copy_error"])
def test_render_staging_is_disposable_and_does_not_touch_other_jobs(tmp_path, monkeypatch, result):
    project = tmp_path / "project"
    shared = project / "public/runtime/premium"
    other = shared / "other" / "other.mp4"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"other")
    source = tmp_path / "private.mp4"
    source.write_bytes(b"private")
    props = {"clips": [{"cutaways": [{"visual": {"type": "video", "path": str(source)}}]}]}
    captured = []

    def run(command, **kwargs):
        path = Path(next(part.split("=", 1)[1] for part in command if part.startswith("--props=")))
        captured.append(path)
        reference = json.loads(path.read_text("utf-8"))["clips"][0]["cutaways"][0]["visual"]["path"]
        assert (project / "public" / reference).read_bytes() == b"private"
        if result == "interrupted":
            raise OSError("interrupted")
        return SimpleNamespace(returncode=int(result == "error"), stderr="failed", stdout="")

    monkeypatch.setattr(remotion_workspace, "remotion_cli_argv", lambda _: ["node", "cli"])
    monkeypatch.setattr(render_props.subprocess, "run", run)
    if result == "copy_error":
        copy = render_props.shutil.copyfile

        def fail_after_copy(src, dst):
            copy(src, dst)
            if Path(src) == source:
                raise OSError("no space left")

        monkeypatch.setattr(render_props.shutil, "copyfile", fail_after_copy)
    if result == "success":
        render_props.render_narrated_cut(props, tmp_path / "movie.mp4", project_dir=project)
    else:
        with pytest.raises(RuntimeError if result == "error" else OSError):
            render_props.render_narrated_cut(props, tmp_path / "movie.mp4", project_dir=project)
    assert len(captured) == int(result != "copy_error")
    assert not any(path.exists() for path in captured)
    assert list(shared.iterdir()) == [other.parent]
    assert other.read_bytes() == b"other" and source.read_bytes() == b"private"


def test_legacy_custom_composition_does_not_silently_drop_cutaways(tmp_path, monkeypatch):
    source = tmp_path / "src/compositions/NarratedCut.tsx"
    source.parent.mkdir(parents=True)
    source.write_text("// custom composition", "utf-8")
    monkeypatch.setattr(remotion_workspace, "remotion_cli_argv", lambda _: pytest.fail("should stop before CLI"))
    props = {"clips": [{"cutaways": [{"visual": {"type": "base"}}]}]}
    with pytest.raises(RuntimeError, match="不支持.*混剪"):
        render_props.render_narrated_cut(props, tmp_path / "movie.mp4", project_dir=tmp_path)
    assert source.read_text("utf-8") == "// custom composition"


@pytest.mark.parametrize("digital", [False, True])
def test_existing_project_receives_shared_track_and_preserves_custom_components(tmp_path, digital):
    folder = tmp_path / "src/compositions"
    folder.mkdir(parents=True)
    standard = folder / "NarratedCut.tsx"
    standard.write_text("// effect-library:4\n", "utf-8")
    if digital:
        remotion_workspace.sync_digital_human_news_sources(tmp_path)
        target = folder / "DigitalHumanNews.tsx"
    else:
        remotion_workspace.sync_narrated_sources(tmp_path)
        target = standard
    assert "CutawayLayer" in target.read_text("utf-8")
    layer = (folder / "CutawayLayer.tsx").read_text("utf-8")
    assert "muted" in layer and "Freeze" in layer and "OffthreadVideo" in layer
    standard.write_text("// manually edited composition\n", "utf-8")
    remotion_workspace.sync_narrated_sources(tmp_path)
    assert "manually edited" in standard.read_text("utf-8")
