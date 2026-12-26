import json
from pathlib import Path
from types import SimpleNamespace

from services.ingestion.render_templates import get_builtin_default_template_id
from services.premium_video.render_props import (
    _relax_browser_launch,
    _render_failure,
    attach_image_paths,
    build_narrated_cut_props,
    render_narrated_cut,
)


def _job(**kwargs):
    return SimpleNamespace(
        plan_json=json.dumps(kwargs.get("plan") or {}, ensure_ascii=False),
        timeline_json=json.dumps(kwargs.get("timeline") or {}, ensure_ascii=False),
        materials_json=json.dumps(kwargs.get("materials") or {}, ensure_ascii=False),
    )


def test_card_only_plan_still_builds_props():
    job = _job(
        plan={"lines": [{"id": "l1", "text": "只有卡片", "visual": {"type": "card", "text": "只有卡片", "value": ""}}]},
        timeline={"lines": [{"id": "l1", "duration": 30, "audio_path": "/a.wav"}]},
    )
    props = build_narrated_cut_props(job)
    assert props["composition"] == "NarratedCut"
    assert props["width"] == 1080 and props["height"] == 1920 and props["fps"] == 24
    assert props["clips"][0]["visual"]["type"] == "card"
    assert props["duck"] == {"db": -20, "fade": 0.2}
    assert "render_with_remotion" not in Path("services/premium_video/render_props.py").read_text(encoding="utf-8")


def test_cleaned_image_uses_cleaned_path_and_failed_keeps_original():
    cleaned = _job(
        plan={"lines": [{"id": "l1", "text": "图", "visual": {"type": "image", "image_id": "i1"}}]},
        timeline={"lines": [{"id": "l1", "duration": 30}]},
        materials={"images": [{"id": "i1", "local_path": "/orig.png", "clean": {"status": "cleaned", "cleaned_path": "/clean.png"}}]},
    )
    failed = _job(
        plan={"lines": [{"id": "l1", "text": "图", "visual": {"type": "image", "image_id": "i1"}}]},
        timeline={"lines": [{"id": "l1", "duration": 30}]},
        materials={"images": [{"id": "i1", "local_path": "/orig.png", "clean": {"status": "failed", "reason": "detect_error"}}]},
    )
    assert build_narrated_cut_props(cleaned)["clips"][0]["visual"]["path"] == "/clean.png"
    failed_props = build_narrated_cut_props(failed)
    assert failed_props["clips"][0]["visual"]["path"] == "/orig.png"
    assert failed_props["clean_notes"][0]["reason"] == "detect_error"


def test_empty_template_id_ignores_local_default_override(monkeypatch, tmp_path):
    local = tmp_path / "config" / "render_templates.local.yaml"
    local.parent.mkdir(parents=True)
    local.write_text("default_template_id: chronicle_archive_tech_blue\n", encoding="utf-8")
    monkeypatch.setattr("services.ingestion.render_templates.RENDER_TEMPLATES_LOCAL_PATH", local)
    job = _job(
        plan={"lines": [{"id": "l1", "text": "图", "visual": {"type": "image", "image_id": "i1"}}]},
        timeline={"lines": [{"id": "l1", "duration": 30}]},
        materials={"images": [{"id": "i1", "local_path": "/orig.png"}]},
    )
    props = build_narrated_cut_props(job)
    assert props["template"]["id"] == get_builtin_default_template_id()
    assert props["template"]["id"] == "flash_news_portrait"


def test_plan_keeps_the_chosen_motion_and_default_template():
    job = _job(
        plan={"lines": [{"id": "l1", "text": "图", "visual": {"type": "image", "image_id": "i1", "animation": "slide_left", "reason": "走势图"}}]},
        timeline={"lines": [{"id": "l1", "duration": 30}]},
        materials={"images": [{"id": "i1", "local_path": "/orig.png"}]},
    )
    props = build_narrated_cut_props(job)
    assert props["clips"][0]["animation"] == "slide_left"
    assert props["template"]["id"] == get_builtin_default_template_id()
    assert props["clips"][0]["visual"]["path"] == "/orig.png"


def _plant_remotion_cli(project: Path, node: Path) -> Path:
    cli = project / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("// cli\n", encoding="utf-8")
    bindir = project / "node_modules" / ".bin"
    bindir.mkdir()
    (bindir / "remotion.cmd").write_text("@echo off\n", encoding="utf-8")
    node_exe = node / "node.exe"
    node_exe.write_text("", encoding="utf-8")
    return cli


def test_render_uses_the_prepared_node(monkeypatch, tmp_path):
    node = tmp_path / "node"
    node.mkdir()
    (node / "npx.cmd").write_text("@echo off\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}", encoding="utf-8")
    cli = _plant_remotion_cli(project, node)
    audio = tmp_path / "line.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setenv("AINEWS_NODE_HOME", str(node))
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(project))
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["cwd"] = kwargs.get("cwd")
        seen["path"] = kwargs.get("env", {}).get("PATH", "")
        props_arg = next(part for part in cmd if str(part).startswith("--props="))
        written = json.loads(Path(props_arg.split("=", 1)[1]).read_text(encoding="utf-8"))
        staged_audio = written["clips"][0]["audio_path"]
        assert staged_audio.startswith("runtime/premium/")
        seen["audio"] = project / "public" / staged_audio
        assert seen["audio"].read_bytes() == audio.read_bytes()
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("services.premium_video.render_props.subprocess.run", fake_run)
    render_narrated_cut({"clips": [{"audio_path": str(audio)}]}, tmp_path / "out.mp4")
    assert seen["cmd"][0] == str(node / "node.exe")
    assert seen["cmd"][1] == str(cli)
    assert "src/Root.tsx" not in seen["cmd"]
    assert "src/index.ts" in seen["cmd"]
    assert "NarratedCut" in seen["cmd"]
    assert seen["cwd"] == str(project)
    assert str(node) in seen["path"]
    assert not seen["audio"].exists()


def test_render_stages_top_level_bgm_asset(monkeypatch, tmp_path):
    node = tmp_path / "node"
    node.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}", encoding="utf-8")
    cli = _plant_remotion_cli(project, node)
    music = tmp_path / "music.mp3"
    music.write_bytes(b"music")
    monkeypatch.setenv("AINEWS_NODE_HOME", str(node))
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(project))

    def fake_run(cmd, **kwargs):
        props_arg = next(part for part in cmd if str(part).startswith("--props="))
        written = json.loads(Path(props_arg.split("=", 1)[1]).read_text(encoding="utf-8"))
        assert written["bgm_path"].startswith("runtime/premium/")
        assert (project / "public" / written["bgm_path"]).read_bytes() == b"music"
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("services.premium_video.render_props.subprocess.run", fake_run)
    render_narrated_cut({"bgm_path": str(music), "clips": []}, tmp_path / "out.mp4")


def test_digital_human_render_syncs_composition_into_job_project(monkeypatch, tmp_path):
    node = tmp_path / "node"
    node.mkdir()
    (node / "npx.cmd").write_text("@echo off\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}", encoding="utf-8")
    _plant_remotion_cli(project, node)
    monkeypatch.setenv("AINEWS_NODE_HOME", str(node))
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(project))
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("services.premium_video.render_props.subprocess.run", fake_run)
    render_narrated_cut(
        {"clips": []},
        tmp_path / "digital.mp4",
        composition="DigitalHumanNews",
        project_dir=project,
    )

    assert "DigitalHumanNews" in seen["cmd"]
    assert 'id="DigitalHumanNews"' in (project / "src" / "Root.tsx").read_text(encoding="utf-8")
    assert (project / "src" / "compositions" / "DigitalHumanNews.tsx").is_file()


def test_render_uses_the_bundled_project_when_runtime_copy_is_old(monkeypatch, tmp_path):
    node = tmp_path / "node"
    node.mkdir()
    (node / "npx.cmd").write_text("@echo off\n", encoding="utf-8")
    stale = tmp_path / "data" / "runtime" / "remotion-project"
    stale.mkdir(parents=True)
    (stale / "package.json").write_text("{}", encoding="utf-8")
    bundled = tmp_path / "app" / "remotion"
    bundled.mkdir(parents=True)
    (bundled / "package.json").write_text("{}", encoding="utf-8")
    _plant_remotion_cli(bundled, node)
    monkeypatch.delenv("REMOTION_PROJECT_DIR", raising=False)
    monkeypatch.setenv("AINEWS_NODE_HOME", str(node))
    monkeypatch.setattr("src.utils.config.Config.ROOT_DIR", tmp_path / "app")
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cwd"] = kwargs.get("cwd")
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr("services.premium_video.render_props.subprocess.run", fake_run)
    render_narrated_cut({"clips": []}, tmp_path / "out.mp4")
    assert seen["cwd"] == str(bundled)


def test_render_fills_image_path_from_the_saved_file(tmp_path):
    from PIL import Image

    image = tmp_path / "shot.png"
    Image.new("RGB", (64, 32), "white").save(image)
    props = {"composition": "DigitalHumanNews", "clips": [{"visual": {"type": "image", "image_id": "i1", "path": ""}}]}

    class Session:
        def get(self, model, key):
            assert key == "i1"
            return SimpleNamespace(local_path=str(image))

    attach_image_paths(Session(), props)
    assert props["clips"][0]["visual"]["path"] == str(image)
    assert props["clips"][0]["visual"]["source_width"] == 64
    assert props["clips"][0]["visual"]["source_height"] == 32


def test_render_stages_a_shared_avatar_video_only_once(tmp_path):
    from services.premium_video.render_props import _stage_for_render

    project = tmp_path / "project"
    source = tmp_path / "avatar.mp4"
    source.write_bytes(b"avatar-video")
    props = {
        "clips": [
            {"avatar_path": str(source)},
            {"avatar_path": str(source)},
        ],
    }

    staged = _stage_for_render(props, project)

    first_path = staged["clips"][0]["avatar_path"]
    second_path = staged["clips"][1]["avatar_path"]
    assert first_path == second_path
    staged_file = project / "public" / first_path
    assert staged_file.read_bytes() == b"avatar-video"
    assert len(list(staged_file.parent.iterdir())) == 1


def test_render_resolves_a_data_relative_image(tmp_path, monkeypatch):
    image = tmp_path / "shot.png"
    image.write_bytes(b"png")
    monkeypatch.setattr("src.utils.paths.resolve_data_path", lambda raw: image)
    props = {"clips": [{"visual": {"type": "image", "image_id": "i1", "path": ""}}]}

    class Session:
        def get(self, model, key):
            return SimpleNamespace(local_path="data/images/shot.png")

    attach_image_paths(Session(), props)
    assert props["clips"][0]["visual"]["path"] == str(image)


def test_browser_launch_waits_through_the_first_bundle(tmp_path):
    script = tmp_path / "node_modules" / "@remotion" / "renderer" / "dist" / "open-browser.js"
    script.parent.mkdir(parents=True)
    script.write_text("timeout: 25000,\n", encoding="utf-8")
    _relax_browser_launch(tmp_path)
    assert script.read_text(encoding="utf-8") == "timeout: 180000,\n"
    _relax_browser_launch(tmp_path)
    assert script.read_text(encoding="utf-8") == "timeout: 180000,\n"


def test_progress_only_stdout_explains_partial_render(tmp_path, monkeypatch):
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path)
    stdout = "\n".join(
        f"Rendered {n}/1370, time remaining: 3m {10 - (n % 10)}s" for n in range(497, 503)
    )
    note = _render_failure("", stdout, job_id="job1")
    assert "502/1370" in note or "501/1370" in note
    assert "time remaining" not in note
    assert "ining:" not in note
    assert (tmp_path / "premium-videos" / "job1" / "last-render.log").is_file()


def test_browser_timeout_during_bundle_is_readable():
    note = _render_failure(
        "at Timeout.onTimeout (BrowserRunner.js:280:20)",
        "Bundling 6%",
    )
    assert note == "出片失败：无头浏览器在打包还没完成时超时了。再出一次片即可。"


def test_react_minified_stack_is_human_readable():
    stderr = (
        "Error: Minified React error #31; visit https://reactjs.org/docs/error-decoder.html\n"
        "at Gk (../../../runtime/remotion-project/node_modules/react-dom/cjs/react-dom.production.min.js:266)\n"
        "at J (../../../runtime/remotion-project/node_modules/scheduler/cjs/scheduler.production.min.js:12)\n"
    )
    note = _render_failure(stderr, "")
    assert "react-dom" not in note
    assert "React 渲染错误 #31" in note


def test_render_says_when_node_is_missing(monkeypatch, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}", encoding="utf-8")
    cli = project / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text("// cli\n", encoding="utf-8")
    monkeypatch.delenv("AINEWS_NODE_HOME", raising=False)
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(project))
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path / "empty-data")
    monkeypatch.setattr("services.premium_video.render_props.shutil.which", lambda _name: None)
    monkeypatch.setattr("services.premium_video.remotion_workspace.ensure_project_dependencies", lambda _project: None)
    try:
        render_narrated_cut({"clips": []}, tmp_path / "out.mp4")
    except RuntimeError as exc:
        assert "Node" in str(exc)
    else:
        raise AssertionError("expected a missing node error")
