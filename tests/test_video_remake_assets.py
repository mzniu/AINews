import base64
import hashlib
import io
import json
import subprocess

import pytest
from PIL import Image

from services.viral_ref import jobs as viral, paths
from src.utils.ffmpeg_bin import find_ffmpeg_exe, find_ffprobe_exe, resolve_ffmpeg_exe, resolve_ffprobe_exe
from tests.test_video_remake import RIGHTS, create, read, source, studio
from tests.test_video_remake_edit import edit, save

SEGMENT = {"version": 1, "start_sec": .5, "end_sec": 1.5, "kind": "video"}
GRANT = {**RIGHTS, "start_sec": .5, "end_sec": 1.5, "script": False}


def test_no_automatic_reuse_on_download_and_no_unscoped_or_stale_extraction(studio):
    client, _, _ = studio
    for rights in ({}, {**RIGHTS, "picture": False}):
        url = create(studio, rights=rights)
        assert client.post(url + "/remake/extract", json=SEGMENT).status_code == 409
    url = create(studio, rights=GRANT)
    for values in ({"start_sec": .49}, {"end_sec": 1.501}, {"start_sec": 1.5}, {"version": 3},
                   {"kind": "audio"}, {"path": "/bad.mp4"}):
        assert client.post(url + "/remake/extract", json={**SEGMENT, **values}).status_code in {409, 422}
    assert not read(client, url)[2].get("cutaway_assets")


@pytest.fixture
def colored(studio):
    if not (find_ffmpeg_exe() and find_ffprobe_exe()):
        pytest.skip("requires FFmpeg")
    client, _, source = studio
    path = paths.job_video_path(source["id"])
    args = [resolve_ffmpeg_exe(), "-y", "-v", "error"]
    for color, length in (("red", .5), ("blue", 1), ("green", .5)):
        args += ["-f", "lavfi", "-i", f"color=c={color}:s=96x64:r=24:d={length}"]
    subprocess.run([*args, "-f", "lavfi", "-i", "sine=duration=2",
                    "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[out]",
                    "-map", "[out]", "-map", "3:a", "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
    meta_path = paths.job_meta_path(source["id"])
    meta = viral._read_json(meta_path)
    meta["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    viral._write_json(meta_path, meta)
    return client, create(studio, rights=GRANT), path


@pytest.mark.parametrize("kind", ["image", "video"])
def test_extract_exact_interval_and_reuse_after_original_removed(colored, kind, tmp_path):
    client, url, src = colored
    res = client.post(url + "/remake/extract", json={**SEGMENT, "kind": kind})
    assert res.status_code == 200, res.text
    asset = res.json()["asset"]
    assert asset["origin"]["start_sec"] == .5 and asset["origin"]["end_sec"] == 1.5
    assert asset["origin"]["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    src.unlink()
    clip = client.get(url + "/cutaway-assets/" + asset["id"]).content
    assert asset["sha256"] == hashlib.sha256(clip).hexdigest()
    if kind == "image":
        assert Image.open(io.BytesIO(clip)).getpixel((12, 15))[2] >= 240
    else:
        streams = subprocess.run([resolve_ffprobe_exe(), "-v", "error", "-show_entries",
                                  "stream=codec_type,nb_frames", "-of", "json", "-"],
                                 input=clip, capture_output=True, check=True)
        assert json.loads(streams.stdout)["streams"] == [{"codec_type": "video", "nb_frames": "24"}]
        pixels = subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-i", "-", "-vf", "scale=1:1",
                                 "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                input=clip, capture_output=True, check=True).stdout
        assert len(pixels) == 24 * 3 and min(pixels[2::3]) > 230
    draft = edit(client, url)
    draft["lines"][0]["shots"] = [{"kind": "asset", "asset_id": asset["id"], "presenter": "hidden"}]
    save(client, url, draft)
    assert client.delete(url + "/cutaway-assets/" + asset["id"]).status_code == 409
    copy = next(tmp_path.rglob(asset["id"] + ".*"))
    copy.write_bytes(b"broken")
    assert any("已变化" in i["message"] for i in read(client, url)[0]["remake"]["issues"])


def test_repeated_recording_is_checked_once_per_read_but_never_across_reads(colored, monkeypatch):
    from services.premium_video import remake

    client, url, _ = colored
    asset = client.post(url + "/remake/extract", json=SEGMENT).json()["asset"]
    draft = edit(client, url)
    for index, line in enumerate(draft["lines"]):
        line["shots"] = [{"kind": "asset", "asset_id": asset["id"], "trim_sec": index / 10,
                          "presenter": "hidden"}]
    save(client, url, draft)
    digests = []
    original = remake.file_digest

    def count(path):
        if path.stem == asset["id"]:
            digests.append(path)
        return original(path)

    monkeypatch.setattr(remake, "file_digest", count)
    work = read(client, url)[0]
    assert len(digests) == 1
    assert not any("已变化" in item["message"] for item in work["remake"]["issues"])
    digests[0].write_bytes(b"new content")
    work = read(client, url)[0]
    assert len(digests) == 2
    assert sum("已变化" in item["message"] for item in work["remake"]["issues"]) == len(draft["lines"])


def test_revoke_rights_blocks_original_copies_and_clears_imported_speech(colored):
    client, url, _ = colored
    asset = client.post(url + "/remake/extract", json=SEGMENT).json()["asset"]
    draft = edit(client, url)
    draft["lines"][0]["shots"] = [{"kind": "asset", "asset_id": asset["id"], "presenter": "pip"}]
    save(client, url, draft)
    version = edit(client, url)["version"]
    assert client.put(url + "/remake/rights", json={"version": version, "rights": {}}).status_code == 200
    assert client.get(url + "/cutaway-assets/" + asset["id"]).status_code == 409
    assert any("授权" in i["message"] for i in read(client, url)[0]["remake"]["issues"])


def test_revoked_locked_media_can_be_unlocked_then_replaced_without_reauthorizing(colored):
    client, url, _ = colored
    asset = client.post(url + "/remake/extract", json=SEGMENT).json()["asset"]
    draft = edit(client, url)
    draft["lines"][0].update(locks=["picture"], shots=[
        {"kind": "asset", "asset_id": asset["id"], "presenter": "hidden"}])
    save(client, url, draft)
    assert client.put(url + "/remake/rights", json={"version": 2, "rights": {}}).status_code == 200
    draft = edit(client, url)
    draft["lines"][0]["locks"] = []
    draft["lines"][1]["text"] = "其他段落还能继续改。"
    save(client, url, draft)
    assert any("授权" in i["message"] for i in read(client, url)[0]["remake"]["issues"])
    assert client.get(url + "/cutaway-assets/" + asset["id"]).status_code == 409
    draft = edit(client, url)
    draft["lines"][1]["shots"] = draft["lines"][0]["shots"]
    save(client, url, draft, expected=409)
    draft = edit(client, url)
    draft["lines"][0]["shots"] = [{"kind": "base"}]
    save(client, url, draft)
    assert not any("授权" in i["message"] for i in read(client, url)[0]["remake"]["issues"])


def test_inspect_only_permitted_interval_and_never_save_a_draft_asset(colored, studio, tmp_path):
    client, url, _ = colored
    before = read(client, url)
    check = url + "/remake/inspect"
    assert client.post(check, json={**SEGMENT, "end_sec": 1.501}).status_code == 409
    assert client.post(check, json={**SEGMENT, "version": 2}).status_code == 409
    assert client.post(create(studio) + "/remake/inspect", json=SEGMENT).status_code == 409
    assert client.post(check, json={**SEGMENT, "kind": "image"}).status_code == 422
    other = create(studio, rights={**GRANT, "start_sec": 0, "end_sec": 2})
    for endpoint, clip, colors in ((check, SEGMENT, "bbb"),
                                  (other + "/remake/inspect", {**SEGMENT, "start_sec": 0, "end_sec": 2}, "rbg")):
        result = client.post(endpoint, json=clip)
        assert result.status_code == 200, result.text
        view = result.json()
        count = int((clip["end_sec"] - clip["start_sec"]) * 24)
        assert view["frames"] == count
        assert [p["frame"] for p in view["samples"]] == [0, count//2, count-1]
        for sample, color in zip(view["samples"], colors):
            image = Image.open(io.BytesIO(base64.b64decode(sample["jpeg"])))
            assert max(image.size) <= 480
            rgb = image.convert("RGB").getpixel((10, 10))
            assert "rgb"[rgb.index(max(rgb))] == color
    assert read(client, url)[1:] == before[1:]
    assert not read(client, other)[2].get("cutaway_assets")
    assert not list(tmp_path.rglob("*.jpg"))
    assert len(list(tmp_path.rglob("*.mp4"))) == 1


def test_relocate_only_matching_file_in_one_draft(colored, studio):
    client, url, src = colored
    sibling = create(studio)
    original = src.read_bytes()
    src.unlink()
    def relink(data):
        return client.post(url + "/remake/source", files={"file": ("local.mp4", data, "video/mp4")})
    assert relink(b"wrong video").status_code == 409
    assert client.get(url + "/remake/source").status_code == 409
    assert relink(original).status_code == 200
    assert client.get(url + "/remake/source").content == original
    assert not src.exists() and client.get(sibling + "/remake/source").status_code == 409
    assert client.post(url + "/remake/extract", json=SEGMENT).status_code == 200
    assert read(client, url)[0]["remake"]["version"] == 1


def test_vfr_and_one_frame_permissions_do_not_include_neighbors(colored, studio, tmp_path):
    client, _, path = colored
    variable = tmp_path / "variable.mp4"
    subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-i", str(path), "-an",
                    "-vf", r"select='lt(n,12)+gte(n,36)+not(mod(n,2))'", "-fps_mode", "vfr",
                    "-c:v", "libx264", str(variable)], check=True)
    variable.replace(path)
    meta_path = paths.job_meta_path(studio[2]["id"])
    meta = viral._read_json(meta_path)
    meta["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    viral._write_json(meta_path, meta)
    url = create(studio, rights=GRANT)
    for end in (.5 + 1/24, 1.5):
        result = client.post(url + "/remake/extract", json={**SEGMENT, "end_sec": end})
        assert result.status_code == 200, result.text
        clip = client.get(url + "/cutaway-assets/" + result.json()["asset"]["id"]).content
        pixels = subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-i", "-", "-vf", "scale=1:1",
                                 "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                input=clip, capture_output=True, check=True).stdout
        assert len(pixels) == round((end-.5)*24)*3 and min(pixels[2::3]) > 230
    response = client.post(url + "/remake/inspect", json={**SEGMENT, "end_sec": .5 + 1/24})
    assert len(response.json()["samples"]) == 1


@pytest.mark.parametrize("stride,variable", [(1, False), (2, False), (1, True)])
def test_automatic_shot_range_begins_with_the_new_picture(colored, studio, monkeypatch, tmp_path, stride, variable):
    from services.viral_ref import motion_cuts, understand

    client, _, src = colored
    if variable:
        target = tmp_path / "uneven.mp4"
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-i", str(src), "-an",
                        "-vf", r"select='lt(n,12)+gte(n,36)+not(mod(n,2))'", "-fps_mode", "vfr",
                        "-c:v", "libx264", str(target)], check=True)
        src = target
    monkeypatch.setattr(motion_cuts, "_analyze_cfg", lambda: {"motion_frame_stride": stride, "motion_debounce_frames": 5})
    monkeypatch.setattr(understand, "transcribe_video", lambda video: [])
    ref = viral.import_reference(src, title="按实际切点选片", radar_key="test-cut")
    viral.reserve_job(ref["id"])
    analyzed = viral.run_reserved(ref["id"], local_only=True)
    assert not analyzed["error"]
    url = create((client, studio[1], {"id": ref["id"], "revision": analyzed["blueprint_revision"]}),
                 rights={"basis": "owned", "picture": True})
    shots = read(client, url)[2]["remake"]["shots"]
    assert [(s["start_sec"], s["end_sec"]) for s in shots] == [(0, .5), (.5, 1.5), (1.5, 2)]
    clip = {k: shots[1][k] for k in ("start_sec", "end_sec")}
    result = client.post(url + "/remake/inspect", json={"version": 1, **clip}).json()
    assert result["frames"] == 24
    for sample in result["samples"]:
        pixel = Image.open(io.BytesIO(base64.b64decode(sample["jpeg"]))).getpixel((10, 10))
        assert pixel[2] > 230, pixel


def test_automatic_fractional_cut_preserves_first_and_last_frame(studio, monkeypatch, tmp_path):
    from services.viral_ref import understand

    if not (find_ffmpeg_exe() and find_ffprobe_exe()):
        pytest.skip("requires FFmpeg")
    client, factory, _ = studio
    path = tmp_path / "fractional.mp4"
    # The blue shot starts on frame 13 and ends before frame 37. A millisecond
    # timestamp rounded upwards silently drops frame 13 and admits frame 37.
    subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=96x64:d=3:r=24",
                    "-vf", "drawbox=c=blue:t=fill:enable='between(n,13,36)'", "-c:v", "libx264", str(path)], check=True)
    monkeypatch.setattr(understand, "transcribe_video", lambda video: [])
    ref = viral.create_job_from_upload(filename="fractional.mp4", content=path.read_bytes())
    viral.reserve_job(ref["id"])
    result = viral.run_reserved(ref["id"], local_only=True)
    assert not result["error"]
    url = create((client, factory, {"id": ref["id"], "revision": result["blueprint_revision"]}),
                 rights={"basis": "owned", "picture": True})
    shot = read(client, url)[2]["remake"]["shots"][1]
    clip = {k: shot[k] for k in ("start_sec", "end_sec")}
    data = client.post(url + "/remake/extract", json={**SEGMENT, **clip}).json()
    video = client.get(url + "/cutaway-assets/" + data["asset"]["id"]).content
    pixels = subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-i", "-", "-vf", "scale=1:1",
                             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                            input=video, capture_output=True, check=True).stdout
    assert len(pixels) == 24 * 3 and min(pixels[2::3]) > 230


def test_undo_material_is_protected(colored):
    client, url, _ = colored
    asset = client.post(url + "/remake/extract", json=SEGMENT).json()["asset"]
    draft = edit(client, url)
    draft["lines"][0]["shots"] = [{"kind": "asset", "asset_id": asset["id"], "presenter": "hidden"}]
    save(client, url, draft)
    draft = edit(client, url)
    draft["lines"][0]["shots"] = [{"kind": "base"}]
    save(client, url, draft)
    assert client.delete(url + "/cutaway-assets/" + asset["id"]).status_code == 409
    assert client.post(url + "/remake/undo", json={"version": 3}).status_code == 200


def test_script_withdrawal_invalidates_old_undo_history(studio):
    client, _, _ = studio
    url = create(studio, rights=RIGHTS)
    draft = edit(client, url)
    draft["lines"][0]["text"] = "我自己的引入"
    save(client, url, draft)
    version = edit(client, url)["version"]
    res = client.put(url + "/remake/rights", json={"version": version, "rights": {}})
    assert res.status_code == 200
    job, plan, pack = read(client, url)
    assert not pack["remake"]["utterances"]
    assert "点击保存" not in str(plan) + str(pack)
    assert "我自己的引入" in str(plan) and not job["remake"]["can_undo"]


def test_changing_picture_rights_preserves_unchanged_script_locks(studio):
    client, _, _ = studio
    url = create(studio, rights=RIGHTS)
    draft = edit(client, url)
    draft["lines"][1]["locks"] = ["text", "picture"]
    save(client, url, draft)
    response = client.put(url + "/remake/rights", json={"version": 2, "rights": {**RIGHTS, "picture": False}})
    assert response.status_code == 200
    assert edit(client, url)["lines"][1] == draft["lines"][1]


def test_withdraw_split_or_embedded_source_script_without_losing_personal_edits(studio):
    client, _, _ = studio
    url = create(studio, rights=RIGHTS)
    draft = edit(client, url)
    draft["lines"][0].update(text="这是我的开场。选择素材。继续。", locks=["text", "order"])
    draft["lines"][1].update(text="注意这里。点击", locks=["text"])
    draft["lines"][2].update(text="保存。看下一步。", locks=["picture", "text"])
    draft["lines"][3].update(text="最后再看一遍。", locks=["text"])
    save(client, url, draft)
    response = client.put(url + "/remake/rights", json={"version": 2, "rights": {}})
    assert response.status_code == 200
    lines = edit(client, url)["lines"]
    assert [line["text"] for line in lines] == ["这是我的开场。继续。", "注意这里。", "看下一步。", "最后再看一遍。"]
    assert [line["locks"] for line in lines] == [["order"], [], ["picture"], ["text"]]


def test_shared_images_must_be_attached_and_confirmed(studio, monkeypatch, tmp_path):
    from services.premium_video import image_library
    client, _, _ = studio
    path = tmp_path / "picture.png"
    Image.new("RGB", (80, 70), "red").save(path)

    def attach(db, pack, query, **kwargs):
        assert query == "教程界面"
        pack["images"].append({"id": "pic", "local_path": str(path)})
        return [{"image_id": "pic", "description": "界面"}], "已找到"

    monkeypatch.setattr(image_library, "search_and_attach", attach)
    url = create(studio)
    res = client.post(url + "/remake/images", json={"query": "教程界面"})
    assert res.json()["items"][0]["image_id"] == "pic"
    assert client.get(url + "/images/pic").status_code == 200
    draft = edit(client, url)
    draft["lines"][0]["shots"] = [{"kind": "image", "image_id": "pic", "presenter": "pip"}]
    save(client, url, draft)
    assert "有权使用" in str(read(client, url)[0]["remake"]["issues"])
    draft = edit(client, url)
    draft["lines"][0]["shots"][0]["licensed"] = True
    save(client, url, draft)
    assert "有权使用" not in str(read(client, url)[0]["remake"]["issues"])
