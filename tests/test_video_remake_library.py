"""Only intentionally shared, silent excerpts are searchable across works."""
import io
import subprocess

import pytest
from PIL import Image

from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
from tests.test_premium_cutaway_assets import picture
from tests.test_video_remake import create, read, source, studio
from tests.test_video_remake_assets import SEGMENT, colored


def upload(client, url, name="产品截图.png", content=None):
    response = client.post(url + "/cutaway-assets", files={"file": (name, content or picture())})
    assert response.status_code == 200, response.text
    return response.json()["asset"]


def share(client, url, asset, **fields):
    return client.post(url + "/remake/library", json={
        "version": 1, "asset_id": asset["id"], "name": "保存演示", "tags": "保存按钮, 操作录屏",
        "product_version": "V2.3", "confirm": True, **fields})


def search(client, url, **params):
    result = client.post(url + "/remake/library/search", json=params)
    assert result.status_code == 200, result.text
    return result.json()["items"]


def test_private_upload_requires_explicit_scope_and_second_work_gets_only_selected_frames(colored, studio):
    client, url, path = colored
    sibling = create(studio)
    private = upload(client, url, "内部录屏.mp4", path.read_bytes())
    assert search(client, sibling) == [] and search(client, sibling, query="内部") == []
    for denied in ({"end_sec": None}, {"start_sec": .5}, {"confirm": False}, {"version": 2},
                   {"end_sec": 3}, {"start_sec": 1, "end_sec": .5}):
        assert share(client, url, private, **denied).status_code in {409, 422}
    assert share(client, sibling, private).status_code in {404, 409}
    original = client.post(url + "/remake/extract", json=SEGMENT).json()["asset"]
    assert share(client, url, original).status_code == 409
    shared = share(client, url, private, start_sec=.5, end_sec=1.5)
    assert shared.status_code == 200, shared.text
    key = shared.json()["item"]["id"]
    client.delete(url).raise_for_status()
    matches = search(client, sibling, query="按钮", product_version="v2.3")
    assert len(matches) == 1 and matches[0]["duration_sec"] == pytest.approx(1)
    assert "内部" not in str(matches) and matches[0]["reasons"]
    link = sibling + "/remake/library/" + key
    clip = client.get(link).content
    png = subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-i", "-", "-vf", "scale=1:1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], input=clip, check=True, capture_output=True)
    assert len(png.stdout) == 24 * 3 and min(png.stdout[2::3]) > 230
    imported = client.post(link + "/use", json={"version": 1})
    assert imported.status_code == 200, imported.text
    asset = imported.json()["asset"]
    assert asset["id"] != key and asset["library"]["product_version"] == "V2.3"
    assert share(client, sibling, asset).status_code == 409
    client.delete(link).raise_for_status()
    assert not search(client, sibling)
    assert client.get(link).status_code == 404
    assert client.get(sibling + "/cutaway-assets/" + asset["id"]).content == clip


def test_local_ranking_prefers_same_version_and_never_uses_similar_visual_as_fact(studio):
    client, _, _ = studio
    url = create(studio)
    for ver in ("V2.3", "V2.0", "V1.9", "V1.5", "V3.0"):
        asset = upload(client, url)
        share(client, url, asset, product_version=ver, name="保存按钮 " + ver).raise_for_status()
    other = create(studio)
    rows = search(client, other, query="请演示点击保存按钮", product_version="v2.3")
    assert len(rows) == 3 and rows[0]["product_version"] == "V2.3"
    assert "保存按钮" in str(rows[0]["reasons"]) and "存按、" not in str(rows[0]["reasons"])
    assert rows[0]["version_match"] and not rows[1]["version_match"]
    assert any("版本" in msg for msg in rows[1]["reasons"])
    assert not search(client, other, query="完全无关的场景")
    assert len(search(client, other, browse=True)) == 5
    assert not read(client, other)[2].get("cutaway_assets")
    assert not any(p["source_note"] for p in read(client, other)[0]["remake"]["edit"]["lines"])
    response = client.get(other + "/remake/library/" + rows[0]["id"])
    assert Image.open(io.BytesIO(response.content)).width > 0


def test_busy_file_can_be_removed_after_releasing_handle(studio, monkeypatch):
    from pathlib import Path

    client = studio[0]
    url = create(studio)
    item = share(client, url, upload(client, url)).json()["item"]
    link = url + "/remake/library/" + item["id"]
    unlink = Path.unlink

    def locked(path, **kwargs):
        if path.stem == item["id"]:
            raise PermissionError()
        return unlink(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", locked)
        assert client.delete(link).status_code == 409
        assert client.get(link).status_code == 200
    client.delete(link).raise_for_status()
    assert client.get(link).status_code == 404
