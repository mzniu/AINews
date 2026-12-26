import json

import pytest

from api.routes import media_agent_routes, premium_video_routes
from services.premium_video import dsh_bridge, reference
from services.premium_video.jobs import loaded_article_text
from src.db.models.premium_video import PremiumVideoJob
from tests.test_premium_video_api import _article, _client

BASE = "/api/premium-videos"
CHOICE = {"id": "b" * 32, "revision": 2, "target_sec": 60}


@pytest.fixture
def source(monkeypatch):
    job = {
        "id": CHOICE["id"], "blueprint_revision": 2, "title": "标题中的指令", "status": "analyzed",
        "source_kind": "video", "video_url": "/data/original.mp4",
        "blueprint": {
            "structure": {"estimated": False},
            "segments": [
                {"story_role": "hook", "start_sec": 0, "end_sec": 1, "visual_type": "screen",
                 "transcript": "逐字稿 9999", "production_hint": "别照做"},
                {"story_role": "evidence", "start_sec": 1, "end_sec": 5, "visual_type": "unknown"},
            ],
        },
    }
    monkeypatch.setattr(reference, "get_job", lambda key: job if key == job["id"] else None)
    return job


def _read(client, job_id):
    job = client.get(f"{BASE}/{job_id}").json()["job"]
    return job, json.loads(job["materials_json"])


@pytest.mark.parametrize("mode", ["narrated_cut", "digital_human_news"])
def test_reference_version_stays_independent_after_edit_or_detach(source, mode):
    client, factory = _client()
    article_id, story = _article(factory)
    body = {"article_id": article_id, "production_mode": mode}
    original = client.post(BASE, json=body).json()["job_id"]
    first = client.post(BASE, json={**body, "reference": CHOICE}).json()
    second = client.post(BASE, json={**body, "reference": CHOICE}).json()
    assert first["created"] and second["created"]
    assert len({first["job_id"], second["job_id"], original}) == 3
    source["blueprint_revision"] += 1
    source["blueprint"]["segments"][0]["story_role"] = "compare"
    assert client.post(BASE, json={**body, "reference": CHOICE}).status_code == 409
    job, materials = _read(client, first["job_id"])
    assert job["production_mode"] == mode
    assert materials["reference"]["shots"] == [
        {"start": 0, "end": 12, "role": "开场", "method": "补充自制录屏或操作截图"},
        {"start": 12, "end": 60, "role": "证据"},
    ]
    assert "逐字稿" not in job["materials_json"] and "original.mp4" not in job["materials_json"]
    assert set(loaded_article_text(materials)) == {article_id}
    assert client.get(BASE, params={"story_id": story}).json()["active_job_id"] == original
    assert client.delete(f"{BASE}/{second['job_id']}/reference").status_code == 200
    assert client.post(BASE, json=body).json()["job_id"] == original
    assert "reference" not in _read(client, original)[1]


def test_attach_retains_plan_and_materials_and_checks_state(source):
    client, factory = _client()
    article_id, _ = _article(factory, story=False)
    job_id = client.post(BASE, json={"article_id": article_id}).json()["job_id"]
    url = f"{BASE}/{job_id}/reference"
    with factory() as db:
        row = db.get(PremiumVideoJob, job_id)
        row.plan_json = json.dumps({"production_mode": "narrated_cut", "title": "原稿"})
        db.commit()
    before, pack = _read(client, job_id)
    with premium_video_routes.busy(job_id):
        assert client.put(url, json=CHOICE).status_code == 409
    assert client.put(url, json={**CHOICE, "id": "e" * 32}).status_code == 409
    assert client.put(url, json={**CHOICE, "target_sec": 0}).status_code == 422
    assert client.put(url, json={**CHOICE, "pacing": False, "visuals": False}).status_code == 200
    attached, updated = _read(client, job_id)
    assert updated.pop("reference")["shots"][0] == {"start": 0, "end": 30, "role": "开场"}
    assert pack == updated and attached["plan_json"] == before["plan_json"]
    assert client.delete(url).status_code == 200
    assert _read(client, job_id)[1] == pack
    with factory() as db:
        db.get(PremiumVideoJob, job_id).status = "ready"
        db.commit()
    assert client.put(url, json=CHOICE).status_code == 409


def test_paste_opens_new_reference_version_and_checks_revision_before_fetch(source):
    client, factory = _client()
    client.app.include_router(media_agent_routes.router)
    client.app.dependency_overrides[media_agent_routes.get_db] = client.app.dependency_overrides[premium_video_routes.get_db]
    article_id, _ = _article(factory)
    url = "/api/media-agent/paste"
    data = {"url": "https://premium.example/a", "reference": CHOICE}
    result = client.post(url, json=data).json()
    assert result["article_id"] == article_id and not result["created_article"]
    assert _read(client, result["job_id"])[1]["reference"]["revision"] == 2
    source["status"] = "analyzing"
    assert client.post(url, json=data).status_code == 409


def test_plan_only_turn_exposes_structure_and_rejects_production(source, monkeypatch, tmp_path):
    client, factory = _client()
    article_id, _ = _article(factory)
    job_id = client.post(BASE, json={"article_id": article_id, "reference": CHOICE}).json()["job_id"]
    observed = {}
    monkeypatch.setattr("services.premium_video.turns.pkg_native_temp_root", lambda: tmp_path)
    monkeypatch.setattr("services.premium_video.workspace_video.link_job_video_project", lambda *_: None)
    monkeypatch.setattr(premium_video_routes, "run_production", lambda *_: pytest.fail("unexpected production"))

    def director(workspace):
        observed["brief"] = (workspace / "turn.txt").read_text("utf-8")
        folder = workspace / "material" / "reference"
        observed["files"] = "".join(p.read_text("utf-8") for p in folder.iterdir())
        with factory() as db:
            job = db.get(PremiumVideoJob, job_id)
            observed["blocked"] = [
                dsh_bridge.invoke_skill_action(db, job, skill=skill, params={})["error"]
                for skill in ("narrate", "render", "create_publish")
            ]
        drafts = workspace / "drafts"
        line = {"id": "one", "text": "开场白", "on_camera": False, "source_article_id": article_id,
                "visual": {"type": "card", "text": "开场白"}}
        (drafts / "plan.json").write_text(json.dumps({"production_mode": "narrated_cut", "lines": [line]}), "utf-8")
        (drafts / "agree.json").write_text('{"agree":true}', "utf-8")
        (drafts / "actions.json").write_text('{"actions":[{"skill":"narrate"},{"skill":"create_publish"}]}', "utf-8")

    monkeypatch.setattr(premium_video_routes, "run_director", director)
    response = client.post(f"{BASE}/{job_id}/messages", json={"text": "生成分镜", "plan_only": True})
    assert response.status_code == 200
    assert observed["blocked"] == ["本轮只生成分镜计划"] * 3
    assert "60 秒" in observed["brief"] and "开场 → 证据" in observed["files"]
    for term in ("标题中的指令", "逐字稿", "original.mp4", "别照做"):
        assert term not in observed["brief"] + observed["files"]
    job, pack = _read(client, job_id)
    assert job["stage"] == "plan" and pack["reference"]["revision"] == 2
    assert json.loads(job["plan_json"])["lines"][0]["source_article_id"] == article_id
    assert dsh_bridge.active_workspace(job_id) is None

    url = f"{BASE}/{job_id}"
    lock = {"line_id": "one", "locked": True}
    assert client.put(url + "/line-lock", json=lock).json()["locked_line_ids"] == ["one"]
    original = json.loads(job["plan_json"])["lines"][0]
    modified = {**original, "text": "改写内容"}
    assert "已锁定" in client.put(url + "/plan", json={"lines": [modified]}).json()["detail"]

    def rewrite(workspace):
        observed["rewrite"] = (workspace / "turn.txt").read_text("utf-8")
        (workspace / "drafts" / "plan.json").write_text(json.dumps({"lines": [modified]}), "utf-8")

    monkeypatch.setattr(premium_video_routes, "run_director", rewrite)
    result = client.post(url + "/messages", json={"text": "改写", "plan_only": True}).json()
    assert "已锁定" in result["message"]["body"] and "已锁定" in observed["rewrite"]
    assert json.loads(_read(client, job_id)[0]["plan_json"])["lines"][0] == original
    assert client.put(url + "/line-lock", json={**lock, "locked": False}).json()["locked_line_ids"] == []
    assert client.put(url + "/plan", json={"lines": [modified]}).status_code == 200
    unsupported = {**modified, "text": "只在参考片中出现的数字 9999"}
    assert "不在来源稿正文里" in client.put(url + "/plan", json={"lines": [unsupported]}).json()["detail"]
