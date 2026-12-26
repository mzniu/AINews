"""Standalone video remakes use frozen, permission-filtered sources."""
import hashlib
import json

import pytest

from services.viral_ref import jobs as viral, paths
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PremiumVideoJob, PresenterProfile
from tests.test_premium_video_api import _client

BASE = "/api/premium-videos"
VIDEO = b"source video data"
RIGHTS = {"basis": "licensed", "picture": True, "script": True, "start_sec": 3, "end_sec": 18}


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "get_data_dir", lambda: tmp_path)
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path)
    row = viral.create_job_from_upload(filename="我的教程.mp4", content=VIDEO, source_platform="channels")
    key = row["id"]
    meta = viral._read_json(paths.job_meta_path(key))
    meta.update(status="analyzed", blueprint_revision=2, duration_sec=25)
    viral._write_json(paths.job_meta_path(key), meta)
    viral._write_json(paths.job_blueprint_path(key), {
        "structure": {}, "style": {"version": 1}, "duration_sec": 25,
        "segments": [
            {"index": i, "start_sec": start, "end_sec": end, "story_role": role,
             "transcript": "旧逐字稿", "on_screen_text": "原片字幕",
             "visual_type": "screen" if role == "demo" else "talking_head"}
            for i, (start, end, role) in enumerate([(0, 4, "hook"), (4, 13, "demo"),
                                                    (13, 20, "compare"), (20, 25, "cta")])
        ],
        "transcript_chunks": [
            {"start": 2.5, "end": 4, "text": "开头不在范围内"},
            {"start": 5, "end": 7, "text": "选择素材。"},
            {"start": 12, "end": 14, "text": "点击保存。"},
            {"start": 14, "end": 19, "text": "越界结论"},
        ],
    })
    return {"id": key, "revision": 2}


@pytest.fixture
def studio(source):
    client, factory = _client()
    with factory() as db:
        db.add_all([PresenterProfile(id="host", name="我的主播", test_status="passed", likeness_authorized=True),
                    PresenterProfile(id="unauthorized", test_status="passed"),
                    PresenterProfile(id="voice", avatar_kind="none", engine="voice", test_status="passed")])
        db.commit()
    return client, factory, source


def create(studio, **kwargs):
    client, _, source = studio
    response = client.post(BASE + "/remakes", json={**source, **kwargs})
    assert response.status_code == 200, response.text
    return BASE + "/" + response.json()["job_id"]


def read(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.text
    job = response.json()["job"]
    return job, json.loads(job["plan_json"]), json.loads(job["materials_json"])


def test_independent_remakes_need_no_news_and_never_inherit_source_media_or_script(studio):
    client, db, source = studio
    url = create(studio)
    assert url != create(studio)
    work, plan, pack = read(client, url)
    assert not work["entry_article_id"] and not work["story_id"]
    with db() as session:
        assert session.query(IngestedArticle).count() == 0
    assert work["production_mode"] == "video_remake" and work["remake"]["version"]
    assert plan["target_sec"] == 25 and len(plan["lines"]) == 4
    assert all(not line["text"] for line in plan["lines"])
    assert [shot["role"] for shot in pack["remake"]["shots"]] == ["开场", "演示", "对比", "收尾"]
    assert pack["remake"]["sha256"] == hashlib.sha256(VIDEO).hexdigest()
    assert not pack.get("cutaway_assets") and not pack["remake"]["rights"]["picture"]
    for forbidden in ("旧逐字稿", "原片字幕", "点击保存", "越界结论", "source.mp4"):
        assert forbidden not in work["materials_json"] + work["plan_json"]
    works = client.get(BASE + "/works").json()["works"]
    assert len(works) == 2 and works[0]["title"] == plan["title"] and "教程" in plan["title"]
    assert client.get(url + "/remake/source").content == VIDEO
    paths.job_video_path(source["id"]).write_bytes(b"changed")
    assert client.get(url + "/remake/source").status_code == 409
    assert client.post(BASE + "/remakes", json=source).status_code == 409
    assert read(client, url)[1] == plan


def test_scoped_script_import_respects_whole_utterances_and_cross_cut_mapping(studio):
    client, _, source = studio
    url = create(studio, rights=RIGHTS, profile_id="host", target_sec=27)
    work, plan, pack = read(client, url)
    assert plan["profile_id"] == "host" and plan["target_sec"] == 27
    snap = pack["remake"]
    assert snap["revision"] == 2 and snap["rights"] == RIGHTS
    assert [u["text"] for u in snap["utterances"]] == ["选择素材。", "点击保存。"]
    assert snap["utterances"][1]["shot_ids"] == [snap["shots"][i]["id"] for i in (1, 2)]
    assert "".join(line["text"] for line in plan["lines"]) == "选择素材。点击保存。"
    assert "越界" not in work["materials_json"] and "旧逐字稿" not in work["materials_json"]
    assert not pack.get("cutaway_assets")
    bp_path = paths.job_blueprint_path(source["id"])
    bp = viral._read_json(bp_path)
    bp["segments"][0]["story_role"] = "body"
    viral._write_json(bp_path, bp)
    assert read(client, url)[2]["remake"] == snap
    picture_only = create(studio, rights={**RIGHTS, "script": False})
    assert "点击保存" not in str(read(client, picture_only))


@pytest.mark.parametrize("chunks", [None, [], [{"start": 0, "end": 1e9, "text": "整片逐字稿"}]])
def test_old_shot_transcripts_cannot_establish_an_utterance_is_in_scope(studio, chunks):
    client, _, source = studio
    bp_path = paths.job_blueprint_path(source["id"])
    bp = viral._read_json(bp_path)
    if chunks is None:
        del bp["transcript_chunks"]
    else:
        bp["transcript_chunks"] = chunks
    viral._write_json(bp_path, bp)
    url = create(studio, rights=RIGHTS)
    work, plan, pack = read(client, url)
    assert not pack["remake"]["utterances"]
    assert not any(row["text"] for row in plan["lines"])
    assert "旧逐字稿" not in work["materials_json"]


@pytest.mark.parametrize("overflow", ["shots", "text"])
def test_reject_oversized_import_before_saving_an_unreadable_draft(studio, overflow):
    client, factory, source = studio
    bp_path = paths.job_blueprint_path(source["id"])
    bp = viral._read_json(bp_path)
    if overflow == "shots":
        bp["segments"] = [{"start_sec": i * .02, "end_sec": (i + 1) * .02}
                          for i in range(1001)]
    else:
        bp["transcript_chunks"] = [{"start": 5, "end": 10, "text": "说" * 2001}]
    viral._write_json(bp_path, bp)
    result = client.post(BASE + "/remakes", json={**source, "rights": RIGHTS})
    assert result.status_code == 409
    assert ("镜头" if overflow == "shots" else "口播") in result.json()["detail"]
    with factory() as db:
        assert not db.query(PremiumVideoJob).count()


def test_source_and_profile_checks_are_server_side(studio):
    client, factory, source = studio
    for bad in ({"revision": 1}, {"id": "0"*32}, {"profile_id": "unauthorized"}, {"profile_id": "voice"},
                {"rights": {**RIGHTS, "end_sec": 26}}, {"rights": {**RIGHTS, "start_sec": 19}},
                {"rights": {**RIGHTS, "basis": "structure"}}, {"rights": {**RIGHTS, "sound": True}},
                {"target_sec": 0}):
        assert client.post(BASE + "/remakes", json={**source, **bad}).status_code in {400, 409, 422}, bad
    with factory() as db:
        assert not db.query(PremiumVideoJob).count()
    url = create(studio)
    for method, endpoint, body in (("put", "plan", {"lines": []}), ("post", "profile", {"profile_id": "voice"}),
                                    ("post", "messages", {"text": "直接出片"}), ("post", "agree", {})):
        assert client.request(method, url + "/" + endpoint, json=body).status_code == 409
