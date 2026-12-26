"""Style is a picture-only edit across both standard production paths."""
import json

import pytest

from api.routes.premium_video_routes import busy
from services.premium_video import qa, remotion_workspace, render_props
from src.db.models.premium_video import PremiumVideoJob
from tests.test_premium_cutaway_assets import draft
from tests.test_premium_cutaway_render import VIDEO, edit, make_job
from tests.test_premium_cutaways import script
from tests.test_premium_video_recipes import STYLE


@pytest.mark.parametrize("digital", [False, True])
def test_style_preserves_timing_avatar_evidence_and_insert_props(tmp_path, monkeypatch, digital):
    job = make_job(tmp_path, monkeypatch, digital)
    edit(job, [{"kind": "base"}, VIDEO])
    build = render_props.build_digital_human_news_props if digital else render_props.build_narrated_cut_props
    old = build(job)
    assert "videoStyle" not in old
    pack = {**json.loads(job.materials_json), "reference": {"video_style": STYLE}}
    job.materials_json = json.dumps(pack)
    assert build(job) == {**old, "videoStyle": STYLE}
    pack["video_style"] = {"preset": "classic", "caption": "standard", "transition": "cut"}
    job.materials_json = json.dumps(pack)
    assert build(job) == old


@pytest.mark.parametrize("status", ["active", "ready", "qa_failed"])
def test_only_change_invalidates_existing_render_and_qa(script, status):
    client, factory, key, url = script
    edit_url = url + "/video-style"
    with factory() as db:
        job = db.get(PremiumVideoJob, key)
        job.video_path, job.qa_json = "video.mp4", '{"ok":true}'
        job.status = status
        db.commit()
        expected = job.plan_json, job.timeline_json
    with busy(key):
        assert client.put(edit_url, json=STYLE).status_code == 409
    assert client.put(edit_url, json={"preset": "file://custom"}).status_code == 422
    assert client.put(edit_url, json={"preset": "classic"}).status_code == 200
    with factory() as db:
        job = db.get(PremiumVideoJob, key)
        assert job.video_path and job.status == status
    assert client.put(edit_url, json=STYLE).status_code == 200
    with factory() as db:
        job = db.get(PremiumVideoJob, key)
        assert job.status == "active" and not job.video_path and not job.qa_json
        assert (job.plan_json, job.timeline_json) == expected
        assert json.loads(job.materials_json)["video_style"] == STYLE
        job.status = "abandoned"
        db.commit()
    assert client.put(edit_url, json={"preset": "classic"}).status_code == 409


def test_custom_project_cannot_silently_ignore_a_style(tmp_path, monkeypatch):
    job = make_job(tmp_path, monkeypatch)
    job.plan_json = json.dumps({**json.loads(job.plan_json), "render": {"composition": "X", "props_path": "x.json"}})
    job.materials_json = json.dumps({"video_style": STYLE})
    monkeypatch.setattr(remotion_workspace, "ensure_job_remotion", lambda *_: pytest.fail("custom render attempted"))
    with pytest.raises(RuntimeError, match="自定义.*样式"):
        qa.apply_render(None, job)


@pytest.mark.parametrize("digital", [False, True])
def test_sync_upgrades_stock_cutaway_projects(tmp_path, digital):
    folder = tmp_path / "src/compositions"
    folder.mkdir(parents=True)
    (folder / "NarratedCut.tsx").write_text("// effect-library:6\n", "utf-8")
    if digital:
        remotion_workspace.sync_digital_human_news_sources(tmp_path)
    else:
        remotion_workspace.sync_narrated_sources(tmp_path)
    source = folder / ("DigitalHumanNews.tsx" if digital else "NarratedCut.tsx")
    assert "videoStyle" in source.read_text("utf-8")
    assert (folder / "VideoStyle.tsx").is_file()
