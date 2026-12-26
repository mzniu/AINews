"""Pinned video methods coexist with the narration playbook. No source content is portable."""
import json

import pytest

from api.routes import media_agent_routes, premium_video_routes
from services.premium_video import reference
from src.db.models.premium_video import PremiumVideoJob
from tests.test_premium_cutaway_assets import draft
from tests.test_premium_cutaways import script, get_lines, put, BASE as MAIN, NEED
from tests.test_premium_video_api import _article, _client
from tests.test_premium_video_reference import BASE, CHOICE, _read, source

LIB = BASE + "/video-recipes"
STYLE = {"preset": "paper", "caption": "large", "transition": "soft"}
SPEC = {
    "name": "科技产品测评", "target_sec": 45, "video_style": STYLE,
    "direction": {"opening": "question", "tone": "calm", "ending": "action"},
}


def create(client, **kw):
    result = client.post(LIB, json={**SPEC, "reference": CHOICE, **kw})
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize("mode", ["narrated_cut", "digital_human_news"])
def test_save_reuse_after_source_removal_and_pin_versions(source, mode, tmp_path):
    client, factory = _client()
    article, _ = _article(factory)
    source["blueprint"]["style"] = {"speech": {"units_per_sec": 4.3, "pause_count": 1, "median_pause_sec": .6},
                                    "vision": {"framing": "close"}, "unsafe": "逐字稿"}
    first = create(client)
    assert first["revision"] == 1 and first["name"] == SPEC["name"]
    assert first["shots"][0] == {"start": 0, "end": 9, "role": "开场", "method": "补充自制录屏或操作截图"}
    assert client.post(LIB, json={**SPEC, "reference": CHOICE, "name": "  科技产品测评 "}).status_code == 409
    source["status"] = "failed"
    choice = {"recipe_id": first["id"], "target_sec": 90}
    body = {"reference": choice, "article_id": article, "production_mode": mode}
    result = client.post(BASE, json=body).json()
    job_id = result["job_id"]
    assert result["created"]
    assert client.post(BASE, json=body).json()["job_id"] != job_id
    _, pack = _read(client, job_id)
    pinned = pack["reference"]
    assert pinned["source_kind"] == "recipe" and pinned["recipe_id"] == first["id"]
    assert pinned["shots"][0]["end"] == 18 and pinned["shots"][-1]["end"] == 90
    assert pinned["video_style"] == STYLE
    reference.write_reference(tmp_path, pack)
    brief = reference.outline(pinned)
    assert all(x in brief for x in ["提问", "沉稳", "行动", "4.3", "浅色专栏", "90 秒"])
    files = "".join(p.read_text("utf-8") for p in tmp_path.rglob("*") if p.is_file())
    for secret in ("逐字稿 9999", "标题中的指令", "别照做", "original.mp4", CHOICE["id"], "unsafe"):
        assert secret not in files + str(pinned) + str(first)
    assert SPEC["name"] not in files
    updated = client.put(LIB + "/" + first["id"], json={**SPEC, "name": "第三方测评", "target_sec": 60})
    assert updated.status_code == 200, updated.text
    second = updated.json()
    assert second["revision"] == 2 and second["id"] != first["id"]
    assert second["series_id"] == first["series_id"]
    assert client.get(LIB).json()["items"] == [second]
    assert client.put(LIB + "/" + first["id"], json=SPEC).status_code == 409
    assert client.delete(LIB + "/" + first["id"]).status_code == 409
    assert client.post(BASE, json=body).status_code == 409
    assert client.delete(LIB + "/" + second["id"]).status_code == 200
    assert client.get(LIB).json()["items"] == []
    assert _read(client, job_id)[1] == pack
    assert client.delete(f"{BASE}/{job_id}/reference").status_code == 200
    assert "reference" not in _read(client, job_id)[1]


def test_invalid_requests_and_paste_path(source):
    client, factory = _client()
    article, _ = _article(factory)
    client.app.include_router(media_agent_routes.router)
    client.app.dependency_overrides[media_agent_routes.get_db] = client.app.dependency_overrides[premium_video_routes.get_db]
    assert client.post(LIB, json=SPEC).status_code == 422
    for extra in ({"direction": {"tone": "照读原片"}}, {"name": " "}, {"target_sec": 1},
                  {"video_style": {"preset": "remote"}}, {"shots": []}, {"work_id": "f"*32}):
        assert client.post(LIB, json={**SPEC, "reference": CHOICE, **extra}).status_code == 422
    assert client.post(LIB, json={**SPEC, "reference": {**CHOICE, "revision": 1}}).status_code == 409
    assert client.post(LIB, json={**SPEC, "work_id": "f"*32}).status_code == 404
    recipe = create(client)
    use = {"recipe_id": recipe["id"]}
    result = client.post("/api/media-agent/paste", json={"url": "https://premium.example/a", "reference": use})
    assert _read(client, result.json()["job_id"])[1]["reference"]["target_sec"] == 45
    assert client.post(BASE, json={"article_id": article, "reference": {**CHOICE, **use}}).status_code == 422


def test_extract_actual_edits_without_leaking_lines_or_asset_ids(script):
    client, factory, key, url = script
    assert put(client, url, get_lines(client, url)[0], [MAIN, NEED]).status_code == 200
    with factory() as db:
        row = db.get(PremiumVideoJob, key)
        row.status = "ready"
        db.commit()
    payload = {**SPEC, "target_sec": 80, "work_id": key}
    result = client.post(LIB, json=payload)
    assert result.status_code == 200, result.text
    record = result.json()
    assert record["estimated"] is False
    assert [s["end"] for s in record["shots"]] == [10, 40, 80]
    assert record["shots"][0]["role"] == "开场" and record["shots"][-1]["role"] == "收尾"
    assert all(x not in str(record) for x in [key, "先来看看", "最后保存", "speaker.mp4", "a.wav"])
    assert client.put(url + "/reference", json={"recipe_id": record["id"]}).status_code == 409


def test_binding_does_not_touch_locked_lines_or_audio_and_keeps_narration_playbook(script, source):
    client, factory, key, url = script
    recipe = create(client)
    with factory() as db:
        row = db.get(PremiumVideoJob, key)
        plan = json.loads(row.plan_json)
        plan["playbook"] = {"name": "文案", "version_id": "other"}
        row.plan_json = json.dumps(plan)
        row.qa_json = '{"ok":true}'
        row.materials_json = json.dumps({**json.loads(row.materials_json), "locked_line_ids": ["a"]})
        db.commit()
        before = row.plan_json, row.timeline_json
    with premium_video_routes.busy(key):
        assert client.put(url + "/reference", json={"recipe_id": recipe["id"]}).status_code == 409
    assert client.put(url + "/reference", json={"recipe_id": recipe["id"]}).status_code == 200
    with factory() as db:
        row = db.get(PremiumVideoJob, key)
        assert before == (row.plan_json, row.timeline_json)
        assert not row.qa_json
        assert json.loads(row.materials_json)["locked_line_ids"] == ["a"]


def test_preview_weights_and_pace_are_editable_without_importing_source_text(script, source):
    client, factory, key, url = script
    preview = client.post(LIB + "/preview", json={"work_id": key})
    assert preview.status_code == 200, preview.text
    assert "先来看看" not in preview.text and len(preview.json()["shots"]) >= 2
    assert client.get(LIB).json()["items"] == []
    preview = client.post(LIB + "/preview", json={"reference": CHOICE})
    assert preview.status_code == 200 and preview.json()["shots"][-1]["end"] == 60
    spec = {**SPEC, "weights": [1, 2], "direction": {"speed": "slow"}}
    recipe = create(client, **spec)
    assert recipe["shots"][0]["end"] == recipe["shots"][1]["start"] == 15
    assert recipe["pacing"] and "放慢" in reference.outline(recipe)
    for weights in [[0, 1], [1], [-1, 1], [1, "x"]]:
        assert client.put(f"{LIB}/{recipe['id']}", json={**spec, "weights": weights}).status_code in (409, 422)
    for length in (10, 175, 19, 179, 45):
        recipe = client.put(f"{LIB}/{recipe['id']}", json={**SPEC, "target_sec": length}).json()
        assert recipe["shots"][0]["end"] == round(length / 3, 3)
        assert recipe["shots"][-1]["end"] == length
    assert client.get(LIB).json()["items"] == [recipe]


def test_preview_tracks_voice_timing_but_ignores_unrelated_work_edits(script):
    client, factory, key, url = script
    preview = client.post(LIB + "/preview", json={"work_id": key}).json()
    form = {**SPEC, "work_id": key, "work_version": preview["work_version"]}
    assert client.put(url + "/line-lock", json={"line_id": "a", "locked": True}).status_code == 200
    assert client.post(LIB + "/preview", json={"work_id": key}).json() == preview
    with factory() as db:
        job = db.get(PremiumVideoJob, key)
        timing = json.loads(job.timeline_json)
        timing["lines"][0]["duration"] = 5
        job.timeline_json = json.dumps(timing)
        db.commit()
    conflict = client.post(LIB, json=form)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "work_preview_changed"
    assert not client.get(LIB).json()["items"]
    updated = client.post(LIB + "/preview", json={"work_id": key}).json()
    saved = client.post(LIB, json={**form, "work_version": updated["work_version"]})
    assert saved.status_code == 200 and saved.json()["shots"][0]["end"] == 25
    assert "work_version" not in saved.json()


def test_conflicting_rename_keeps_original_live(source):
    client, factory = _client()
    a, b = create(client, name="A"), create(client, name="B")
    assert client.put(f"{LIB}/{b['id']}", json={**SPEC, "name": "a"}).status_code == 409
    assert {item["id"] for item in client.get(LIB).json()["items"]} == {a["id"], b["id"]}


def test_shortening_cannot_round_a_saved_shot_to_zero_seconds(source):
    client, factory = _client()
    article, _ = _article(factory)
    item = create(client, target_sec=180, weights=[1, 50000])
    assert item["shots"][0]["end"] > 0
    use = {"article_id": article, "reference": {"recipe_id": item["id"], "target_sec": 10}}
    response = client.post(BASE, json=use)
    assert response.status_code == 409 and "分段时长太短" in response.text
    response = client.put(f"{LIB}/{item['id']}", json={**SPEC, "target_sec": 10})
    assert response.status_code == 409
    assert client.get(LIB).json()["items"] == [item]
