"""Whole-film suggestions use local metadata. Nothing is copied until selection."""
import pytest

from services.premium_video import remake_library
from tests.test_video_remake import RIGHTS, create, read, source, studio
from tests.test_video_remake_assets import colored
from tests.test_video_remake_edit import edit, save
from tests.test_video_remake_library import share, upload


def suggestions(client, url, version=2, **params):
    result = client.post(url + "/remake/storyboard", json={"version": version, **params})
    assert result.status_code == 200, result.text
    return result.json()["rows"]


def apply(client, url, choices, version=2, expected=200, **params):
    result = client.post(url + "/remake/storyboard/apply", json={
        "version": version, "choices": choices, "confirm": True, **params})
    assert result.status_code == expected, result.text
    return result.json()


def pick(part, item, source="library", index=0):
    return {"line_id": f"part-{part}", "index": index, "source": source, "id": item["id"]}


@pytest.fixture
def storyboard(studio):
    client, _, _ = studio
    other = create(studio)
    personal = upload(client, other, "不共享的保存录屏.png")
    shared = share(client, other, personal, name="保存按钮示意图").json()["item"]
    url = create(studio)
    draft = edit(client, url)
    draft["lines"][0].update(text="开头保持出镜。", locks=["picture"])
    draft["lines"][1].update(text="点击保存按钮。", locks=["text"])
    draft["lines"][2].update(text="看保存按钮的区别。", shots=[
        {"kind": "missing", "need": "保存按钮", "presenter": "pip", "position": "left", "weight": 3},
        {"kind": "base", "presenter": "hidden", "weight": 1}])
    draft["lines"][3].update(text="最后回到讲解。")
    save(client, url, draft)
    return client, url, shared


def test_suggest_scoped_visuals_without_copying_or_touching_the_draft(storyboard, tmp_path):
    client, url, shared = storyboard
    local = upload(client, url, "保存按钮本稿.png")
    before = read(client, url)
    rows = suggestions(client, url)
    assert [row["action"] for row in rows] == ["keep", "match", "match", "keep", "host"]
    assert all(not r["interval"] for r in rows)
    assert [c["id"] for c in rows[1]["candidates"]] == [local["id"], shared["id"]]
    assert rows[1]["candidates"][0]["source"] == "draft"
    assert "匹配 保存按钮" in rows[1]["candidates"][0]["reasons"]
    assert rows[1]["presenter"] == "hidden" and rows[2]["presenter"] == "pip"
    assert "不共享" not in str(rows) and "原片字幕" not in str(rows) and str(tmp_path) not in str(rows)
    assert "sha256" not in str(rows)
    assert read(client, url)[1:] == before[1:]
    assert suggestions(client, url, product_version="v2.3")[1]["candidates"][0]["id"] == shared["id"]


def test_unspecified_missing_visual_still_uses_the_narrated_action(storyboard):
    client, url, shared = storyboard
    draft = edit(client, url)
    draft["lines"][1]["shots"] = [{"kind": "missing", "presenter": "hidden", "need": "请补充演示画面"}]
    save(client, url, draft)
    candidates = suggestions(client, url, version=3)[1]["candidates"]
    assert candidates and candidates[0]["id"] == shared["id"]
    assert "匹配 保存按钮" in candidates[0]["reasons"]


def test_source_suggestion_can_only_open_an_intersecting_interval(studio):
    client, _, _ = studio
    url = create(studio, rights={**RIGHTS, "start_sec": 6, "end_sec": 11, "script": False})
    rows = suggestions(client, url, version=1)
    assert rows[1]["interval"] == {"start_sec": 6, "end_sec": 11}
    assert rows[1]["action"] == "inspect" and not rows[1]["candidates"]
    assert all(not rows[i]["interval"] for i in (0, 2, 3))
    assert not read(client, url)[2].get("cutaway_assets")
    apply(client, url, [pick(2, {"id": "1"*32}, "original")], version=1, expected=422)


def test_apply_only_selected_shots_once_and_undo_as_one_edit(storyboard):
    client, url, shared = storyboard
    before = edit(client, url)
    selected = [pick(2, shared), pick(3, shared)]
    for invalid in ([pick(1, shared)], [pick(3, shared, index=1)], [pick(4, shared)],
                    [selected[0], selected[0]], [*selected, pick(2, {"id": "0"*32})]):
        apply(client, url, invalid, expected=409)
    apply(client, url, selected, confirm=False, expected=409)
    assert not read(client, url)[2].get("cutaway_assets")
    result = apply(client, url, selected)
    assert result["version"] == 3
    apply(client, url, selected, expected=409)
    work, _, pack = read(client, url)
    after = work["remake"]["edit"]
    assert len(pack["cutaway_assets"]) == 1
    one, two, three, four = after["lines"]
    assert one == before["lines"][0] and four == before["lines"][3]
    assert two["text"] == before["lines"][1]["text"] and two["locks"] == ["text"]
    assert two["shots"][0]["asset_id"] == three["shots"][0]["asset_id"] == pack["cutaway_assets"][0]["id"]
    assert two["shots"][0]["presenter"] == "hidden"
    assert three["shots"][0]["position"] == "left" and three["shots"][0]["weight"] == 3
    assert three["shots"][1] == before["lines"][2]["shots"][1]
    client.post(url + "/remake/undo", json={"version": 3}).raise_for_status()
    assert edit(client, url)["lines"] == before["lines"]


def test_pick_draft_asset_rechecks_contents_without_copying_and_respects_other_edits(storyboard, tmp_path):
    client, url, _ = storyboard
    local = upload(client, url, "保存按钮.png")
    selected = [pick(2, local, "draft")]
    original = next(tmp_path.rglob(local["id"] + ".png"))
    content = original.read_bytes()
    original.write_bytes(b"changed")
    apply(client, url, selected, expected=409)
    assert edit(client, url)["version"] == 2
    original.write_bytes(content)
    apply(client, url, selected)
    work, _, pack = read(client, url)
    assert work["remake"]["edit"]["lines"][1]["shots"][0]["asset_id"] == local["id"]
    assert len(pack["cutaway_assets"]) == 1
    assert suggestions(client, url, version=3)[1]["action"] == "keep"


def test_apply_cleans_up_earlier_copies_on_failure_and_rejects_foreign_files(storyboard, studio, tmp_path):
    client, url, shared = storyboard
    other = create(studio)
    private = upload(client, other)
    second = share(client, other, private, name="保存按钮图二").json()["item"]
    apply(client, url, [pick(2, private, "draft")], expected=409)
    before = read(client, url)
    remake_library.path_for(second).write_bytes(b"changed")
    apply(client, url, [pick(2, shared), pick(3, second)], expected=409)
    assert read(client, url)[1:] == before[1:]
    assert not list((tmp_path / "premium-videos" / before[0]["id"] / "cutaways").glob("*"))


def test_same_version_and_real_video_length_are_visible_in_a_maximum_of_three_suggestions(storyboard, studio, colored):
    client, url, _ = storyboard
    other = create(studio)
    movie = upload(client, other, "录屏.mp4", colored[2].read_bytes())
    for version in ("新版", "旧版", "内测版", "待发布"):
        share(client, other, movie, product_version=version, start_sec=0, end_sec=.5).raise_for_status()
    rows = suggestions(client, url, product_version="新版")
    matches = rows[1]["candidates"]
    assert len(matches) == 3 and matches[0]["product_version"] == "新版"
    assert matches[0]["duration_sec"] == pytest.approx(.5) and "短" in str(matches[0]["reasons"])
    assert "版本不同" in str(matches[1]["reasons"])
