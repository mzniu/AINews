import json

import pytest

from api.routes.premium_video_routes import busy
from src.db.models.premium_video import PremiumVideoJob
from tests.test_video_remake import RIGHTS, create, read, source, studio


def edit(client, url):
    return read(client, url)[0]["remake"]["edit"]


def save(client, url, draft, expected=200):
    result = client.put(url + "/remake", json=draft)
    assert result.status_code == expected, result.text
    return result.json()


def test_remake_style_shares_draft_version_and_undo(studio):
    client, _, _ = studio
    url = create(studio)
    old = edit(client, url)
    style = {"preset": "paper", "caption": "large", "transition": "soft"}
    result = save(client, url, {**old, "video_style": style})
    assert read(client, url)[2]["video_style"] == style
    assert client.put(url + "/video-style", json={"preset": "signal"}).status_code == 409
    save(client, url, old, 409)
    assert client.post(url + "/remake/undo", json={"version": result["version"]}).status_code == 200
    assert edit(client, url)["video_style"] == old["video_style"]


def test_preserve_independent_locks_and_reject_stale_writers(studio):
    client, _, _ = studio
    url = create(studio, profile_id="host", rights=RIGHTS)
    original = edit(client, url)
    first = edit(client, url)
    first["lines"][0].update(text="这次我来演示。", locks=["text"])
    first["lines"][1]["locks"] = ["picture"]
    first["lines"][2]["locks"] = ["order"]
    with busy(url.split("/")[-1]):
        save(client, url, first, 409)
    save(client, url, first)
    save(client, url, original, 409)
    for index, change in [(0, {"text": "换成新开头", "locks": []}),
                          (1, {"shots": [{"kind": "base", "presenter": "hidden"}]})]:
        current = edit(client, url)
        current["lines"][index].update(change)
        assert "锁定" in save(client, url, current, 409)["detail"]
    current = edit(client, url)
    current["lines"].reverse()
    assert "顺序" in save(client, url, current, 409)["detail"]
    current = edit(client, url)
    current["lines"][1]["text"] = "修改文案不会改变已锁定的画面"
    current["lines"][0]["shots"][0]["presenter"] = "hidden"
    save(client, url, current)
    updated = edit(client, url)
    assert updated["lines"] == current["lines"]
    assert client.post(url + "/remake/undo", json={"version": current["version"]}).status_code == 409
    assert client.post(url + "/remake/undo", json={"version": updated["version"]}).status_code == 200
    restored = edit(client, url)
    assert restored["lines"] == first["lines"] and restored["version"] > updated["version"]


def test_add_skip_remap_source_notes_and_validate_facts(studio):
    client, _, _ = studio
    url = create(studio)
    draft = edit(client, url)
    assert len(read(client, url)[0]["remake"]["issues"]) >= 4
    draft.update(title="我做字幕的办法", profile_id="host")
    lines = draft["lines"]
    lines[0]["text"] = "我的操作分为两步。"
    lines[0]["shot_ids"] += lines.pop(1)["shot_ids"]
    lines[1]["text"] = "来看看效果。"
    lines.pop()
    lines.append({"id": "my-case", "role": "扩充", "text": "这次节省了20秒。"})
    save(client, url, draft)
    job, plan, pack = read(client, url)
    assert [row["id"] for row in plan["lines"]] == ["part-1", "part-3", "my-case"]
    assert pack["skipped_shot_ids"] == ["shot-4"]
    assert not plan["lines"][-1]["shot_ids"]
    assert any(issue["id"] == "my-case" and "20" in issue["message"] for issue in job["remake"]["issues"])
    assert client.get("/api/premium-videos/works").json()["works"][0]["title"] == draft["title"]
    draft = edit(client, url)
    draft["lines"][-1]["source_note"] = "自测记录，节省20秒"
    save(client, url, draft)
    assert not read(client, url)[0]["remake"]["issues"]


@pytest.mark.parametrize("bad", [
    {"id": "part-2"}, {"id": "../../test"}, {"shot_ids": ["unknown"]},
    {"shots": [{"kind": "asset", "asset_id": "a"*32, "presenter": "hidden"}]},
    {"shots": [{"kind": "image", "image_id": "ignored", "presenter": "full"}]},
    {"shots": [{"kind": "base", "presenter": "unknown"}]},
    {"text": r"C:\Users\bad\file"}, {"on_camera": False},
])
def test_edit_rejects_ambiguous_lines_and_unavailable_files(studio, bad):
    client, _, _ = studio
    url = create(studio)
    draft = edit(client, url)
    draft["lines"][0].update(bad)
    response = client.put(url + "/remake", json=draft)
    assert response.status_code in {400, 409, 422}, response.text
    assert edit(client, url)["version"] == 1


def test_picture_edits_keep_voice_and_continuous_lips_but_speech_does_not(studio):
    client, factory, _ = studio
    url = create(studio, profile_id="host")
    draft = edit(client, url)
    draft["lines"][0]["text"] = "开始。"
    save(client, url, draft)
    with factory() as session:
        job = session.get(PremiumVideoJob, url.split("/")[-1])
        job.stage = "render"
        job.timeline_json = json.dumps({"lines": [{"id": "part-1", "audio_path": "ok.wav", "duration": 1}],
                                        "avatar": {"path": "ok.mp4"}})
        job.video_path = "old.mp4"
        session.commit()
    draft = edit(client, url)
    draft["lines"][0]["shots"][0].update(presenter="pip", position="left")
    save(client, url, draft)
    job, _, _ = read(client, url)
    assert not job["video_path"] and "ok.wav" in job["timeline_json"] and "ok.mp4" in job["timeline_json"]
    draft = edit(client, url)
    draft["lines"][0]["text"] = "新的开场。"
    save(client, url, draft)
    job, _, _ = read(client, url)
    assert job["stage"] == "narration" and "ok.wav" not in job["timeline_json"] and "ok.mp4" not in job["timeline_json"]
