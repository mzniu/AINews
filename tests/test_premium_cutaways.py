"""Montage edits are versioned per sentence and never rewrite narration."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from api.routes.premium_video_routes import busy
from services.premium_video import jobs, plan_readiness, qa
from src.db.models.premium_video import PremiumVideoJob
from tests.test_premium_cutaway_assets import draft, picture

BASE = {"kind": "base", "weight": 1}
NEED = {"kind": "missing", "need": "补充自制录屏或操作截图", "weight": 3}


@pytest.fixture
def script(draft):
    client, factory, job_id, assets = draft
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        plan = {"production_mode": "narrated_cut", "lines": [
            {"id": key, "text": text, "source_article_id": job.entry_article_id,
             "visual": {"type": "card", "text": text}}
            for key, text in [("a", "先来看看"), ("b", "最后保存")]
        ]}
        job.plan_json = json.dumps(plan)
        job.stage = "render"
        job.timeline_json = json.dumps({
            "narration_sig": jobs.narration_input_signature(plan),
            "avatar": {"path": "speaker.mp4"},
            "lines": [{"id": key, "duration": 4, "audio_path": key + ".wav"} for key in ("a", "b")],
        })
        materials = json.loads(job.materials_json)
        materials["reference"] = {
            "pacing": True, "visuals": True, "target_sec": 40, "shots": [
                {"start": 0, "end": 5, "role": "开场", "method": "原创数据卡"},
                {"start": 5, "end": 20, "role": "演示", "method": NEED["need"]},
                {"start": 20, "end": 40, "role": "收尾"},
            ],
        }
        job.materials_json = json.dumps(materials)
        db.commit()
    return client, factory, job_id, assets.rsplit("/", 1)[0]


def get_lines(client, url):
    return client.get(url).json()["job"]["cutaway_editor"]


def put(client, url, line, shots):
    return client.put(url + "/cutaways", json={"line_id": line["id"], "version": line["version"], "shots": shots})


def test_busy_reservation_is_exclusive_and_not_cleared_by_contender():
    from api.routes.premium_video_routes import job_is_busy

    with busy("same"):
        with busy("other"):
            assert job_is_busy("same") and job_is_busy("other")
        with pytest.raises(HTTPException) as error:
            with busy("same"):
                pass
        assert error.value.status_code == 409 and job_is_busy("same")
    assert not job_is_busy("same")


def test_transcoding_blocks_writes_until_commit_without_starting_director(script, monkeypatch):
    from api.routes import premium_video_routes as routes

    client, factory, job_id, url = script
    entered, finish = threading.Event(), threading.Event()
    original = routes.import_asset

    def suspended(*args):
        entered.set()
        assert finish.wait(15)
        return original(*args)

    monkeypatch.setattr(routes, "import_asset", suspended)
    monkeypatch.setattr(routes, "handle_text", lambda *a, **k: pytest.fail("should not start director"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        uploading = pool.submit(client.post, url + "/cutaway-assets", files={"file": ("own.png", picture())})
        try:
            assert entered.wait(10)
            assert not client.get(url + "/activity").json()["busy"]
            assert client.put(url + "/plan", json={"lines": []}).status_code == 409
            assert client.put(url + "/line-lock", json={"line_id": "a", "locked": True}).status_code == 409
            assert client.post(url + "/messages", json={"text": "改稿"}).status_code == 409
            assert client.post(url + "/abandon").status_code == 409
            assert client.delete(url).status_code == 409
        finally:
            finish.set()
        assert uploading.result().status_code == 200
    assert client.put(url + "/line-lock", json={"line_id": "a", "locked": True}).status_code == 200
    with factory() as db:
        pack = json.loads(db.get(PremiumVideoJob, job_id).materials_json)
        assert pack["locked_line_ids"] == ["a"] and pack["cutaway_assets"][0]["name"] == "own.png"


def test_library_preview_render_and_gap_checks_share_the_same_image(script, tmp_path):
    from services.premium_video.render_props import attach_image_paths, build_narrated_cut_props
    from src.db.models.ingestion import ArticleImage

    client, factory, job_id, url = script
    original, cleaned = tmp_path / "source.png", tmp_path / "clean.png"
    original.write_bytes(b"original")
    cleaned.write_bytes(picture())
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        db.add(ArticleImage(id="pic", article_id=job.entry_article_id, original_url="https://example.com/s.png",
                            local_path=str(original), download_status="ok"))
        pack = json.loads(job.materials_json)
        pack["images"] = [{"id": "pic", "clean": {"status": "cleaned", "cleaned_path": str(cleaned)}},
                          {"id": "local", "local_path": str(cleaned)}]
        jobs.update_materials(job, pack)
        db.commit()
    shots = [{"kind": "image", "image_id": key} for key in ("pic", "local")]
    assert put(client, url, get_lines(client, url)[0], shots).status_code == 200
    with factory() as db:
        props = attach_image_paths(db, build_narrated_cut_props(db.get(PremiumVideoJob, job_id)))
        assert [s["visual"]["path"] for s in props["clips"][0]["cutaways"]] == [str(cleaned)] * 2
    for key in ("pic", "local"):
        assert client.get(url + "/images/" + key).content == cleaned.read_bytes()
    cleaned.unlink()
    assert client.get(url + "/images/pic").content == original.read_bytes()
    assert client.get(url + "/images/local").status_code == 404
    first, second = get_lines(client, url)
    assert len(first["issues"]) == 1 and "镜头 2" in first["issues"][0] and "丢失" in first["issues"][0]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert "镜头 2" in plan_readiness.render_block_reason(job, json.loads(job.plan_json))
    assert put(client, url, second, shots).status_code == 400
    assert put(client, url, first, shots[:1]).status_code == 200
    assert not get_lines(client, url)[0]["issues"]


def test_fixing_gaps_retires_only_the_obsolete_render_error(script):
    from services.premium_video.advance import advance_after_agree

    client, factory, job_id, url = script
    for line in get_lines(client, url):
        assert put(client, url, line, [NEED]).status_code == 200
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert "第 1 句" in advance_after_agree(db, job, "render")
        db.commit()
    first, second = get_lines(client, url)
    assert put(client, url, first, []).status_code == 200
    assert "第 2 句" in client.get(url).json()["job"]["error"]
    assert put(client, url, second, []).status_code == 200
    assert not client.get(url).json()["job"]["error"]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.error = "原配音文件缺失"
        db.commit()
    assert put(client, url, get_lines(client, url)[0], [NEED]).status_code == 200
    assert client.get(url).json()["job"]["error"] == "原配音文件缺失"


def test_reloading_draft_does_not_resurrect_old_cut_but_finished_work_can_recover(script):
    client, factory, job_id, url = script
    durable = qa.cut_file(job_id)
    durable.write_bytes(b"previous render")
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.video_path = str(durable)
        db.commit()
    assert client.get(url + "/video").content == b"previous render"
    assert put(client, url, get_lines(client, url)[0], [NEED]).status_code == 200
    assert not client.get(url).json()["job"]["video_url"]
    assert client.get(url + "/video").status_code == 404
    assert durable.is_file()
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.status = "ready"
        db.commit()
    assert client.get(url + "/video").content == b"previous render"


def test_reference_retimes_to_audio_only_when_adopted_and_reports_gap(script, monkeypatch):
    client, factory, job_id, url = script
    first, second = get_lines(client, url)
    assert first["duration_sec"] == 4 and not first["estimated"]
    assert not first["shots"] and not first["issues"] and not second["suggestion"]
    suggested = first["suggestion"]
    assert [shot["kind"] for shot in suggested] == ["base", "missing"]
    assert suggested[1]["need"] == NEED["need"]
    assert suggested[1]["weight"] == 3 * suggested[0]["weight"]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert not plan_readiness.render_block_reason(job, json.loads(job.plan_json))
        speech, old_plan = job.timeline_json, job.plan_json
    assert put(client, url, first, suggested).status_code == 200
    edited, other = get_lines(client, url)
    assert edited["shots"] == suggested and "录屏" in edited["issues"][0]
    assert not other["issues"]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert not job.video_path and not job.qa_json and job.stage == "render"
        assert job.timeline_json == speech and job.plan_json == old_plan
        reason = plan_readiness.render_block_reason(job, json.loads(job.plan_json))
        assert "第 1 句" in reason and "镜头 2" in reason and "录屏" in reason
        monkeypatch.setattr(qa, "render_narrated_cut", lambda *_a, **_k: pytest.fail("renderer must not run"))
        with pytest.raises(RuntimeError, match="录屏"):
            qa.apply_render(db, job)
    assert put(client, url, first, []).status_code == 409
    assert put(client, url, edited, []).status_code == 200
    assert not get_lines(client, url)[0]["shots"]


def test_fill_gap_then_replace_or_remove_without_regenerating_voice(script, tmp_path):
    client, factory, job_id, url = script
    first = get_lines(client, url)[0]
    asset = client.post(url + "/cutaway-assets", files={"file": ("a.png", picture())}).json()["asset"]
    path = url + "/cutaway-assets/" + asset["id"]
    insert = {"kind": "asset", "asset_id": asset["id"], "weight": 2}
    with busy(job_id):
        assert put(client, url, first, [insert]).status_code == 409
    assert put(client, url, first, [BASE, insert]).status_code == 200
    assert client.delete(path).status_code == 409
    edited = get_lines(client, url)[0]
    assert not edited["issues"]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert jobs.narration_matches_plan(job)
        assert json.loads(job.timeline_json)["avatar"]["path"] == "speaker.mp4"
        assert not plan_readiness.render_block_reason(job, json.loads(job.plan_json))
        job.video_path, job.qa_json = "re-render.mp4", '{"ok":true}'
        db.commit()
    assert put(client, url, edited, edited["shots"]).status_code == 200
    assert client.get(url).json()["job"]["video_path"] == "re-render.mp4"
    next(tmp_path.rglob("*.png")).unlink()
    assert "丢失" in get_lines(client, url)[0]["issues"][0]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert "丢失" in plan_readiness.render_block_reason(job, json.loads(job.plan_json))
    assert put(client, url, edited, []).status_code == 200
    assert client.delete(path).status_code == 200


@pytest.mark.parametrize("invalid", [
    {"kind": "asset", "asset_id": "outside"},
    {"kind": "image", "image_id": "other-article"},
    {"kind": "asset", "path": "C:/original.mp4"},
    {"kind": "base", "weight": 0}, {"kind": "base", "weight": -1},
    {"kind": "missing", "need": " "}, {"kind": "base", "trim_sec": 1},
    {"kind": "video", "url": "https://example.com"},
])
def test_reject_arbitrary_paths_invalid_weights_and_foreign_material(script, invalid):
    client, _, _, url = script
    first = get_lines(client, url)[0]
    assert put(client, url, first, [invalid]).status_code in {400, 422}
    assert not get_lines(client, url)[0]["shots"]


def test_digital_evidence_motion_and_duplicate_ids_cannot_be_replaced(script):
    client, factory, job_id, url = script
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        plan = json.loads(job.plan_json)
        plan["production_mode"] = "digital_human_news"
        plan["lines"][0].update(chapter="evidence", evidence_asset_id="doc")
        plan["lines"][1]["visual"] = {"type": "motion", "kind": "number"}
        job.plan_json = json.dumps(plan)
        db.commit()
    first, second = get_lines(client, url)
    assert "证据" in first["restricted"] and "动画" in second["restricted"]
    for line in (first, second):
        assert not line["suggestion"]
        assert put(client, url, line, [NEED]).status_code == 400
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.plan_json = json.dumps({"lines": [{"id": "a"}, {"id": "a"}]})
        db.commit()
    assert put(client, url, first, [NEED]).status_code == 409


def test_script_rewrite_requires_reconfirmation_and_removes_deleted_tracks(script):
    client, factory, job_id, url = script
    first, second = get_lines(client, url)
    for line in (first, second):
        assert put(client, url, line, [NEED]).status_code == 200
    old = get_lines(client, url)[0]
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        plan = json.loads(job.plan_json)
        plan["lines"].pop()
        plan["lines"][0]["text"] = "导演重写了这句"
        jobs.update_plan(job, plan)
        assert set(json.loads(job.materials_json)["cutaways"]) == {"a"}
        db.commit()
    assert put(client, url, old, []).status_code == 409
    current = get_lines(client, url)[0]
    assert "重新确认" in current["issues"][0] and current["estimated"]
    assert put(client, url, current, [NEED]).status_code == 200
    assert "重新确认" not in str(get_lines(client, url)[0]["issues"])


def test_estimates_without_audio_merges_flashes_and_respects_free_pacing(script):
    client, factory, job_id, url = script
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.timeline_json = "{}"
        pack = json.loads(job.materials_json)
        ref = pack["reference"]
        ref["shots"][0]["end"] = .1
        ref["shots"][1]["start"] = .1
        jobs.update_materials(job, pack)
        db.commit()
    first = get_lines(client, url)[0]
    assert first["estimated"] and first["duration_sec"] > 0
    assert len(first["suggestion"]) == 1 and first["suggestion"][0]["kind"] == "missing"
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        ref["pacing"] = False
        jobs.update_materials(job, pack)
        db.commit()
    assert not any(row["suggestion"] for row in get_lines(client, url))


def test_director_can_request_a_visual_and_see_gap_without_receiving_files(script, tmp_path):
    from services.premium_video.turns import _turn_brief, _write_materials

    client, factory, job_id, url = script
    client.post(url + "/cutaway-assets", files={"file": ("personal-name.png", picture())})
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        pack = json.loads(job.materials_json)
        pack.pop("reference")
        jobs.update_materials(job, pack)
        plan = json.loads(job.plan_json)
        plan["lines"][0]["visual_need"] = "补一段保存操作"
        jobs.update_plan(job, plan)
        db.commit()
    line = get_lines(client, url)[0]
    assert line["suggestion"] == [{"kind": "missing", "need": "补一段保存操作", "weight": 1}]
    assert put(client, url, line, line["suggestion"]).status_code == 200
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        workspace = tmp_path / "workspace"
        for name in ("images", "articles", "related"):
            (workspace / "material" / name).mkdir(parents=True)
        _write_materials(workspace, json.loads(job.materials_json))
        brief = _turn_brief(job, "复核")
        index = (workspace / "material" / "cutaways.json").read_text("utf-8")
        assert "cutaways.json" in brief and "补一段保存操作" in index
        assert "personal-name.png" not in index + brief and "line_key" not in index
