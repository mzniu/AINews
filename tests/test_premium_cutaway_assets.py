"""User-supplied B-roll stays local to one draft, independently of speech."""
import io
import json
import subprocess

import pytest
from PIL import Image

from api.routes.premium_video_routes import busy
from src.db.models.premium_video import PremiumVideoJob
from src.utils.ffmpeg_bin import find_ffmpeg_exe, find_ffprobe_exe, resolve_ffmpeg_exe, resolve_ffprobe_exe
from tests.test_premium_video_api import _article, _client


def picture():
    out = io.BytesIO()
    Image.new("RGB", (90, 80), "olive").save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def draft(tmp_path, monkeypatch):
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path)
    client, factory = _client()
    article, _ = _article(factory)
    job_id = client.post("/api/premium-videos", json={"article_id": article}).json()["job_id"]
    url = f"/api/premium-videos/{job_id}/cutaway-assets"
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.timeline_json = '{"avatar":{"path":"presenter.mp4"}}'
        job.video_path = "video.mp4"
        job.qa_json = '{"ok":true}'
        db.commit()
    return client, factory, job_id, url


def test_image_upload_preview_and_delete_are_per_draft(draft, tmp_path):
    client, factory, job_id, url = draft
    response = client.post(url, files={"file": ("../自制图.png", picture(), "image/png")})
    assert response.status_code == 200, response.text
    asset = response.json()["asset"]
    assert asset["kind"] == "image" and asset["name"] == "自制图.png"
    assert (asset["width"], asset["height"]) == (90, 80)
    assert str(tmp_path) not in str(asset) and "path" not in asset
    path = f"{url}/{asset['id']}"
    preview = client.get(path)
    assert preview.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(preview.content)).size == (90, 80)
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        assert job.video_path == "video.mp4" and job.qa_json == '{"ok":true}'
        assert json.loads(job.timeline_json)["avatar"]["path"] == "presenter.mp4"
        assert json.loads(job.materials_json)["cutaway_assets"] == [asset]
        article = job.entry_article_id
    second = client.post("/api/premium-videos", json={
        "article_id": article, "production_mode": "digital_human_news",
    }).json()["job_id"]
    assert client.get(path.replace(job_id, second)).status_code == 404
    assert client.delete(path.replace(job_id, second)).status_code == 404
    with busy(job_id):
        assert client.delete(path).status_code == 409
    assert client.delete(path).status_code == 200
    assert client.get(path).status_code == 404
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


@pytest.mark.parametrize("name,data", [
    ("损坏.png", b"not an image"), ("x.mp4", b"not a video"), ("x.txt", b"test"),
    ("fake.mp4", picture()), ("missing.jpg", b""),
])
def test_rejects_invalid_media_without_residue(draft, tmp_path, name, data):
    client, factory, job_id, url = draft
    response = client.post(url, files={"file": (name, data)})
    assert response.status_code == 400
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    with factory() as db:
        assert not json.loads(db.get(PremiumVideoJob, job_id).materials_json).get("cutaway_assets")


def test_upload_size_busy_readonly_and_job_cleanup(draft, tmp_path, monkeypatch):
    from services.premium_video import cutaway_assets, cleanup

    client, factory, job_id, url = draft
    payload = {"file": ("图.png", picture())}
    with busy(job_id):
        assert client.post(url, files=payload).status_code == 409
    with monkeypatch.context() as small:
        small.setattr(cutaway_assets, "MAX_BYTES", 5)
        assert client.post(url, files=payload).status_code == 400
    assert client.post(url, files=payload).status_code == 200
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        job.status = "ready"
        job.video_path = ""
        db.commit()
        assert client.post(url, files=payload).status_code == 409
        monkeypatch.setattr(cleanup, "_director_dir", lambda _: tmp_path / "unused")
        cleanup._remove_job_files(job)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


@pytest.mark.skipif(not (find_ffmpeg_exe() and find_ffprobe_exe()), reason="requires local FFmpeg")
def test_screen_recording_is_seekable_and_has_no_source_audio(draft, tmp_path):
    client, _, _, url = draft
    source = tmp_path / "demo.mov"
    subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=96x128:d=1",
                    "-f", "lavfi", "-i", "anullsrc=r=48000", "-t", "1", "-c:v", "libx264",
                    "-c:a", "aac", str(source)], check=True)
    response = client.post(url, files={"file": (source.name, source.read_bytes())})
    assert response.status_code == 200, response.text
    asset = response.json()["asset"]
    assert asset["kind"] == "video" and asset["duration_sec"] == pytest.approx(1, abs=.05)
    path = f"{url}/{asset['id']}"
    assert client.get(path, headers={"Range": "bytes=0-19"}).status_code == 206
    preview = client.get(path)
    assert preview.headers["content-type"] == "video/mp4"
    probe = subprocess.run([resolve_ffprobe_exe(), "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", "-"],
                           input=preview.content, capture_output=True, check=True)
    assert json.loads(probe.stdout)["streams"] == [{"codec_type": "video"}]
