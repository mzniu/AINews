"""Personal styles are deliberate, immutable, scoped and never a factual source."""
import json

import pytest

from src.db.models.premium_video import PremiumVideoJob, VideoRelease
from src.db.models.publishing import PublishJob
from tests.test_premium_publish_task import _account
from tests.test_video_remake import create, read, source, studio
from tests.test_video_remake_edit import edit, save
from tests.test_video_remake_writing import writer


@pytest.fixture
def personal(studio):
    client, factory, _ = studio
    url = create(studio, profile_id="host")
    with factory() as db:
        _account(db, "demo", "wechat_channels", "演示账号")
        _account(db, "other", "douyin", "另一个号")
        db.commit()
    return client, url, url + "/remake/styles"


STYLE = {"name": "我的教程", "account_id": "demo", "voice": "先提问，操作时直说动作。",
         "avoid": "不要使用颠覆式", "video_style": {"caption": "large", "preset": "paper", "transition": "soft"}}


def test_immutable_versions_cannot_cross_accounts_or_replace_locked_edits(personal, writer):
    client, url, root = personal
    for bad in ({"account_id": "ghost"}, {"voice": r"打开 D:\Users\alex"}, {"name": " "}, {"voice": ""}):
        assert client.post(root, json={**STYLE, **bad}).status_code in {409, 422}
    response = client.post(root, json=STYLE)
    assert response.status_code == 200, response.text
    first = response.json()["style"]
    assert first["revision"] == 1
    revised = {**STYLE, "base_id": first["id"], "voice": "给出结论。"}
    assert client.post(root, json={**revised, "account_id": "other"}).status_code == 409
    second = client.post(root, json=revised).json()["style"]
    assert second["revision"] == 2 and second["id"] != first["id"]
    assert client.post(root, json=revised).status_code == 409
    assert not client.get(root, params={"account_id": "other"}).json()["styles"]
    rows = client.get(root, params={"account_id": "demo"}).json()["styles"]
    assert [r["id"] for r in rows] == [second["id"], first["id"]]
    draft = edit(client, url)
    assert not draft["writing"].get("style_id")
    draft["lines"][0].update(text="开头不变。", locks=["text", "picture"])
    save(client, url, draft)
    draft = edit(client, url)
    draft["writing"]["style_id"] = "0" * 32
    assert client.put(url + "/remake", json=draft).status_code == 409
    draft["writing"]["style_id"] = first["id"]
    draft["video_style"] = first["video_style"]
    save(client, url, draft)
    assert read(client, url)[1]["personal_style"]["revision"] == 1
    assert edit(client, url)["lines"] == draft["lines"]
    params = {"version": 3, "instruction": "按资料改稿", "article_id": "news", "style_id": first["id"]}
    brief = client.post(url + "/remake/brief", json=params).json()
    assert not writer[1]
    assert brief["payload"]["personal_style"] == {"voice": STYLE["voice"], "avoid": STYLE["avoid"]}
    assert "demo" not in str(brief) and "我的教程" not in str(brief) and first["id"] not in str(brief)
    writer[2]["changes"] = [{"id": "part-2", "text": "看这里。", "quote": STYLE["voice"], "add_after": True}]
    params["consent"] = brief["consent"]
    assert client.post(url + "/remake/suggest", json={**params, "style_id": second["id"]}).status_code == 409
    assert not client.post(url + "/remake/suggest", json=params).json()["changes"]
    assert len(writer[1]) == 1
    client.post(url + "/remake/undo", json={"version": 3}).raise_for_status()
    assert not edit(client, url)["writing"]["style_id"] and not read(client, url)[1].get("personal_style")


def samples(factory):
    with factory() as db:
        for index in range(4):
            key = "work-" + str(index)
            plan = {"title": "案例" + str(index), "lines": [{"text": "试过了吗？", "on_camera": True},
                    {"text": "不应复用的素材和数据 93742。", "on_camera": False}]}
            db.add(PremiumVideoJob(id=key, entry_article_id="", status="ready", video_path=key + ".mp4",
                                   plan_json=json.dumps(plan), timeline_json=json.dumps({"lines": [{"duration": 2}, {"duration": 4}]})))
            db.add(PublishJob(id=key, source_type="premium_video", source_id=key, account_id="other" if index == 3 else "demo",
                              status="published", video_path=key + ".mp4", title=plan["title"]))
            db.add(VideoRelease(publish_job_id=key, work_id=key, video_path=key + ".mp4",
                                style_json=json.dumps(STYLE["video_style"])))
        db.commit()


def test_extract_statistics_only_from_selected_account_with_no_implicit_save(personal, studio):
    client, url, root = personal
    samples(studio[1])
    catalog = client.get(root, params={"account_id": "demo"}).json()
    assert len(catalog["samples"]) == 3 and "93742" not in str(catalog)
    selected = [s["id"] for s in catalog["samples"]]
    for ids in (selected[:2], [*selected, "work-3"], [*selected, selected[0]], ["missing"] * 3):
        assert client.post(root + "/analyze", json={"account_id": "demo", "ids": ids}).status_code in {409, 422}
    response = client.post(root + "/analyze", json={"account_id": "demo", "ids": selected})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["video_style"] == STYLE["video_style"]
    assert "提问" in data["voice"] and "出镜" in data["voice"] and "字" in data["voice"]
    assert "93742" not in str(data) and "素材" not in str(data) and "试过" not in str(data)
    assert not client.get(root, params={"account_id": "demo"}).json()["styles"]
    assert edit(client, url)["version"] == 1


def test_absolute_render_and_relative_published_path_refer_to_the_same_cut(personal, studio, tmp_path):
    client, _, root = personal
    samples(studio[1])
    with studio[1]() as db:
        key = "work-0"
        cut = tmp_path / "premium-videos" / "first-cut.mp4"
        cut.parent.mkdir(parents=True, exist_ok=True)
        cut.write_bytes(b"first")
        db.get(PremiumVideoJob, key).video_path = str(cut)
        stored = "data/premium-videos/first-cut.mp4"
        db.get(PublishJob, key).video_path = stored
        db.get(VideoRelease, key).video_path = stored
        db.commit()
    data = {"account_id": "demo", "ids": ["work-0", "work-1", "work-2"]}
    response = client.post(root + "/analyze", json=data)
    assert response.status_code == 200, response.text
    with studio[1]() as db:
        db.get(PremiumVideoJob, key).video_path = str(cut.with_name("second-cut.mp4"))
        db.commit()
    assert client.post(root + "/analyze", json=data).status_code == 409
