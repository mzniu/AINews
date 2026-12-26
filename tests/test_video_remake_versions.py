"""New editions own their clips, speech and render inputs even after the parent is removed."""
import json

from tests.test_video_remake import BASE, read, source, studio
from tests.test_video_remake_assets import SEGMENT, colored
from tests.test_video_remake_edit import edit, save
from tests.test_video_remake_production import production, run


def fork(client, url):
    version = edit(client, url)["version"]
    response = client.post(url + "/remake/duplicate", json={"version": version})
    assert response.status_code == 200, response.text
    return BASE + "/" + response.json()["job_id"]


def test_only_selected_clips_and_locks_follow_the_version(colored, tmp_path):
    client, url, src = colored
    asset = client.post(url + "/remake/extract", json=SEGMENT).json()["asset"]
    client.post(url + "/remake/extract", json={**SEGMENT, "kind": "image"}).raise_for_status()
    data = edit(client, url)
    data["lines"][0].update(locks=["picture"], shots=[
        {"kind": "asset", "asset_id": asset["id"], "presenter": "hidden", "trim_sec": .2}])
    save(client, url, data)
    assert client.post(url + "/remake/duplicate", json={"version": 1}).status_code == 409
    raw = src.read_bytes()
    src.unlink()
    client.post(url + "/remake/source", files={"file": ("found.mp4", raw)}).raise_for_status()
    copy = fork(client, url)
    work, _, pack = read(client, copy)
    assert copy != url and pack["remake_version"] == 1 and not pack.get("remake_history")
    assert pack["remake_parent"] == {"job_id": url.split("/")[-1], "version": 2}
    assert work["remake"]["edit"]["lines"] == edit(client, url)["lines"]
    assert pack["cutaway_assets"] == [asset]
    assert read(client, url)[2]["remake"] == pack["remake"]
    assert len(list(tmp_path.rglob(asset["id"] + ".mp4"))) == 2
    client.delete(url).raise_for_status()
    assert client.get(copy + "/remake/source").content == raw
    assert client.get(copy + "/cutaway-assets/" + asset["id"]).status_code == 200


def test_separate_finished_version_keeps_verified_cache_without_approval(production):
    client, _, url, calls = production
    run(client, url, "preview")
    run(client, url, "export", preview_id=read(client, url)[0]["remake"]["preview_id"])
    before = read(client, url)[0]
    copy = fork(client, url)
    work, _, pack = read(client, copy)
    assert work["status"] == "active" and not work["video_url"]
    assert work["remake"]["avatar_ready"] and not work["remake"]["preview_id"]
    assert url.split("/")[-1] not in work["timeline_json"]
    assert json.loads(work["qa_json"]) == {}
    draft = edit(client, copy)
    draft["lines"][2]["shots"][0].update(presenter="pip", position="left")
    save(client, copy, draft)
    assert read(client, url)[0]["qa_json"] == before["qa_json"]
    client.delete(url).raise_for_status()
    run(client, copy, "preview")
    run(client, copy, "export", preview_id=read(client, copy)[0]["remake"]["preview_id"])
    assert calls.count("lips") == 1 and calls.count("render") == 2
    assert len([c for c in calls if c.startswith("speak:")]) == 4
    draft2 = fork(client, copy)
    data = edit(client, draft2)
    data["lines"][1]["text"] = "只修改这段话。"
    save(client, draft2, data)
    run(client, draft2, "preview")
    assert calls[-2:] == ["speak:只修改这段话。", "preview"]
    assert len([c for c in calls if c.startswith("speak:")]) == 5
