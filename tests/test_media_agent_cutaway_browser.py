"""Exercise the real editor against a disposable, loopback-only work database."""
import json
import os
import socket
import subprocess
import threading
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.db.models.premium_video import PremiumVideoJob
from src.utils.ffmpeg_bin import find_ffmpeg_exe, find_ffprobe_exe, resolve_ffmpeg_exe
from tests.test_premium_cutaway_assets import draft, picture
from tests.test_premium_cutaways import script, get_lines

ROOT = Path(__file__).resolve().parents[1]
EDGE = Path(os.environ.get("AINEWS_TEST_BROWSER", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"))
pytestmark = pytest.mark.skipif(not EDGE.is_file(), reason="set AINEWS_TEST_BROWSER to a local Chromium browser")


@contextmanager
def application(app):
    import uvicorn

    app.mount("/static", StaticFiles(directory=ROOT / "static"))
    app.add_api_route("/media-agent", lambda: FileResponse(ROOT / "static/media_agent.html"))
    app.add_api_route("/api/ingestion/render-templates", lambda: {"templates": []})
    app.add_api_route("/api/digital-human/profiles", lambda: {"profiles": []})
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", log_config=None)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(150):
                if server.started:
                    break
                time.sleep(.02)
            assert server.started
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(5)


@pytest.fixture
def studio(script):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    client, _, job_id, _ = script
    with application(client.app) as host, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=str(EDGE), headless=True)
        page = browser.new_page(viewport={"width": 1370, "height": 840})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(host + "/") else route.abort())
        page.set_default_timeout(5000)
        yield page, host + "/media-agent?work=" + job_id
        browser.close()
        assert not errors


def test_preview_tracks_audio_and_deletes_only_unreferenced_uploads(studio, script, tmp_path):
    page, address = studio
    client, factory, job_id, url = script
    speech = tmp_path / "audio.wav"
    with wave.open(str(speech), "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", "NONE"))
        out.writeframes(bytes(4 * 8000 * 2))
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        timeline = json.loads(job.timeline_json)
        timeline["lines"][0]["audio_path"] = str(speech)
        job.timeline_json = json.dumps(timeline)
        db.commit()
    page.add_init_script("window.Audio = class extends Audio {constructor(src) {super(src); window.voice=this}}")
    page.goto(address)
    entry = page.locator('[data-cutaway="0"]').first
    entry.click()
    dialog = page.get_by_role("dialog", name="编辑镜头")
    dialog.get_by_role("button", name="采用建议").click()
    dialog.get_by_role("button", name="配音预览").click()
    page.wait_for_function("window.voice.currentTime > 0")
    page.evaluate("voice.pause(); voice.currentTime = 2")
    page.wait_for_function("document.querySelector('dialog .mc-time').innerText.endsWith('　2 秒 / 4 秒')", timeout=1500)
    assert dialog.locator('[data-shot="1"]').get_attribute("aria-pressed") == "true"
    dialog.get_by_role("button", name="停止预览").click()
    assert page.evaluate("voice.paused")
    dialog.locator('input[type="file"]').set_input_files({"name": "自有图.png", "mimeType": "image/png", "buffer": picture()})
    image = dialog.locator('img[src*="cutaway-assets"]')
    image.wait_for()
    src = image.get_attribute("src")
    dialog.locator(".mc-library summary").click()
    assert dialog.get_by_role("button", name="删除素材").is_disabled()
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    entry.click()
    dialog.get_by_role("button", name="恢复主画面").click()
    dialog.locator(".mc-library summary").click()
    assert dialog.get_by_role("button", name="删除素材").is_disabled()
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    entry.click()
    dialog.locator(".mc-library summary").click()
    dialog.get_by_role("button", name="删除素材").click()
    assert client.get(src).status_code == 200
    dialog.get_by_role("button", name="确认删除").click()
    dialog.locator(".mc-library").wait_for(state="hidden")
    assert client.get(src).status_code == 404
    dialog.get_by_role("button", name="＋ 添加镜头").click()
    dialog.get_by_role("button", name="取消").click()
    assert dialog.is_visible()
    dialog.get_by_role("button", name="放弃改动").click()
    dialog.wait_for(state="hidden")
    assert not get_lines(client, url)[0]["shots"]


def test_edit_review_upload_reorder_and_reset_from_phone_and_desktop(studio, script, tmp_path):
    page, address = studio
    client, _, _, url = script
    page.goto(address)
    entry = page.locator('[data-cutaway="0"]').first
    entry.click()
    dialog = page.get_by_role("dialog", name="编辑镜头")
    dialog.get_by_role("button", name="采用建议").click()
    assert dialog.locator("[data-shot]").count() == 2
    dialog.get_by_role("button", name="保存镜头").click()
    page.locator("[data-gap]").first.wait_for()
    assert len(get_lines(client, url)[0]["issues"]) == 1
    page.locator("[data-gap]").first.click()
    dialog.locator('input[type="file"]').set_input_files({"name": "截图.png", "mimeType": "image/png", "buffer": picture()})
    dialog.locator('img[src*="cutaway-assets"]').first.wait_for()
    assert dialog.locator('img[src*="cutaway-assets"]').first.evaluate("el=>el.decode().then(()=>el.naturalWidth)") == 90
    dialog.get_by_role("button", name="前移").click()
    dialog.locator('input[name="weight"]').fill("2")
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    assert not page.locator("[data-gap]").count()
    shots = get_lines(client, url)[0]["shots"]
    assert shots[0]["kind"] == "asset" and shots[0]["weight"] == 2 and shots[1]["kind"] == "base"
    page.evaluate("localStorage.setItem('ainews-theme','dark')")
    page.set_viewport_size({"width": 375, "height": 720})
    page.reload()
    entry.click()
    assert dialog.locator("[data-shot]").count() == 2
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().bottom <= innerHeight")
    assert dialog.locator('input[name="weight"]').input_value() == "2"
    if find_ffmpeg_exe() and find_ffprobe_exe():
        recording = tmp_path / "screen.mp4"
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=navy:s=96x96:d=2", "-c:v", "libx264", str(recording)], check=True)
        dialog.locator('input[type="file"]').set_input_files(recording)
        video = dialog.locator("video")
        video.wait_for()
        page.wait_for_function("document.querySelector('dialog video')?.readyState >= 1")
        assert video.evaluate("v=>v.muted && v.duration === 2")
        dialog.locator('input[name="trim_sec"]').fill("0.5")
        assert "定格" in dialog.locator(".mc-settings").inner_text()
        assert dialog.locator(".mc-scroll").evaluate("d => d.scrollWidth <= d.clientWidth")
        dialog.get_by_role("button", name="保存镜头").click()
        dialog.wait_for(state="hidden")
        assert get_lines(client, url)[0]["shots"][0]["trim_sec"] == .5
        entry.click()
    dialog.get_by_role("button", name="恢复主画面").click()
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    assert not get_lines(client, url)[0]["shots"]


def test_board_shows_used_library_shots_and_reopens_missing_file_at_its_slot(studio, script, tmp_path):
    page, address = studio
    _, factory, job_id, _ = script
    shot = tmp_path / "chart.png"
    shot.write_bytes(picture())
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        pack = json.loads(job.materials_json)
        pack["images"] = [{"id": "chart", "local_path": str(shot), "description": '「季度」图 "一"'}]
        job.materials_json = json.dumps(pack)
        db.commit()
    page.goto(address)
    page.locator('[data-cutaway="0"]').first.click()
    dialog = page.get_by_role("dialog", name="编辑镜头")
    dialog.get_by_role("button", name="采用建议").click()
    dialog.locator("select").select_option("image/chart")
    assert dialog.locator("img").evaluate("el => el.decode().then(() => el.naturalWidth)") == 90
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    assert page.locator('.ma-shot img[src$="/images/chart"]').count() == 1
    assert "镜头 2" in page.locator(".ma-shot-preview").text_content()
    shot.unlink()
    page.reload()
    page.locator("[data-gap]").click()
    assert dialog.locator('[data-shot="1"]').get_attribute("aria-pressed") == "true"
    assert "丢失" in dialog.locator(".mc-feedback").inner_text()
    dialog.locator("select").select_option("base")
    assert "丢失" not in dialog.locator(".mc-feedback").inner_text()
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    assert not page.locator("[data-gap]").count()


def test_opening_shots_waits_for_edited_script_and_preserves_rejected_text(studio, script, monkeypatch):
    from services.premium_video import jobs

    page, address = studio
    page.goto(address)
    field = page.locator("#line-0")
    entry = page.locator('[data-cutaway="0"]').first
    dialog = page.get_by_role("dialog", name="编辑镜头")

    def delayed_save(db, job, lines, *_args):
        time.sleep(.2)
        if not lines[0]["text"].strip():
            return ["请写口播"]
        plan = json.loads(job.plan_json)
        plan["lines"] = lines
        jobs.update_plan(job, plan)
        return []

    monkeypatch.setattr(jobs, "save_plan", delayed_save)
    field.fill("全新的开场词")
    entry.click()
    dialog.wait_for()
    assert dialog.locator(".mc-script").inner_text() == "全新的开场词"
    assert "预计" in dialog.locator("header").inner_text()
    dialog.get_by_role("button", name="取消").click()
    field.fill("")
    entry.click()
    page.locator("#line-error-0").filter(has_text="请写口播").wait_for()
    assert not dialog.is_visible() and field.input_value() == ""
    entry.click()
    assert not dialog.is_visible()
    field.fill("重新填写开场词")
    entry.click()
    dialog.wait_for()
    assert dialog.locator(".mc-script").inner_text() == "重新填写开场词"
