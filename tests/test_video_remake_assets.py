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
