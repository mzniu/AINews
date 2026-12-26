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
    from api.routes import media_agent_routes, premium_video_routes

    app.include_router(media_agent_routes.router)
    app.dependency_overrides[media_agent_routes.get_db] = app.dependency_overrides[premium_video_routes.get_db]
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


@pytest.fixture
def editable_script(script):
    """Provide a loaded source so the production plan validator can check every edit."""
    from services.premium_video import jobs

    _, factory, job_id, _ = script
    with factory() as db:
        job = db.get(PremiumVideoJob, job_id)
        pack = json.loads(job.materials_json)
        pack["articles"] = [{"id": job.entry_article_id, "loaded": True, "text": "先来看看，最后保存。"}]
        job.materials_json = json.dumps(pack)
        db.commit()
    return jobs.save_plan


def test_opening_shots_waits_for_edited_script_and_preserves_rejected_text(studio, editable_script):
    page, address = studio
    page.goto(address)
    field = page.locator("#line-0")
    entry = page.locator('[data-cutaway="0"]').first
    dialog = page.get_by_role("dialog", name="编辑镜头")

    field.fill("全新的开场词")
    entry.click()
    dialog.wait_for()
    assert dialog.locator(".mc-script").inner_text() == "全新的开场词"
    assert "预计" in dialog.locator("header").inner_text()
    dialog.get_by_role("button", name="取消").click()
    field.fill("")
    entry.click()
    page.locator("#line-error-0").filter(has_text="缺少编号、口播或来源稿").wait_for()
    assert not dialog.is_visible() and field.input_value() == ""
    entry.click()
    assert not dialog.is_visible()
    field.fill("重新填写开场词")
    entry.click()
    dialog.wait_for()
    assert dialog.locator(".mc-script").inner_text() == "重新填写开场词"


def test_rapid_script_edits_survive_the_previous_save_and_open_the_right_shot(studio, script, editable_script, monkeypatch):
    from services.premium_video import jobs

    page, address = studio
    client, _, _, url = script
    started = threading.Event()
    release = threading.Event()

    def slow_first_save(db, job, lines, *_args):
        if not started.is_set():
            started.set()
            assert release.wait(5)
        return editable_script(db, job, lines, *_args)

    monkeypatch.setattr(jobs, "save_plan", slow_first_save)
    page.goto(address)
    page.locator("#line-0").fill("首句已经更新")
    try:
        page.locator("#line-1").fill("下一句也更新了")
        assert started.wait(3)
        page.locator('[data-cutaway="1"]').first.click()
    finally:
        release.set()
    dialog = page.get_by_role("dialog", name="编辑镜头")
    dialog.wait_for()
    assert dialog.locator(".mc-script").inner_text() == "下一句也更新了"
    saved = json.loads(client.get(url).json()["job"]["plan_json"])
    assert [line["text"] for line in saved["lines"]] == ["首句已经更新", "下一句也更新了"]


def test_refresh_during_typing_keeps_focus_and_the_next_unsaved_sentence(studio, editable_script):
    page, address = studio
    page.goto(address)
    page.locator("#line-0").fill("更新第一句")
    held = []
    page.route("**/api/ingestion/render-templates", lambda route: held.append(route), times=1)
    with page.expect_request("**/api/ingestion/render-templates"):
        page.locator("#line-1").focus()
    second = page.locator("#line-1")
    second.fill("还没打完")
    with page.expect_response("**/api/digital-human/profiles"):
        held[0].continue_()
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert second.input_value() == "还没打完"
    assert second.evaluate("el => document.activeElement === el")
    second.fill("下一句打完了")
    page.locator('[data-cutaway="1"]').first.click()
    assert page.locator("dialog .mc-script").inner_text() == "下一句打完了"


def test_late_script_save_does_not_reopen_a_work_after_switching(studio, script, editable_script):
    page, address = studio
    client, factory, job_id, url = script
    with factory() as db:
        article = db.get(PremiumVideoJob, job_id).entry_article_id
    other = client.post("/api/premium-videos", json={
        "article_id": article, "production_mode": "digital_human_news",
    }).json()["job_id"]
    page.goto(address)
    page.locator("#line-0").fill("切换作品前的最后一次输入")
    saves, loads = [], []
    page.route("**/plan", lambda route: saves.append(route), times=1)
    page.route("**/premium-videos/" + other, lambda route: loads.append(route), times=1)
    with page.expect_request("**/premium-videos/" + other):
        page.locator(f'.work-link[data-id="{other}"]').click()
    with page.expect_response("**/plan"):
        saves[0].continue_()
    loads[0].continue_()
    page.locator(f'.work-link.is-active[data-id="{other}"]').wait_for()
    assert page.evaluate("sessionStorage.getItem('ainews-media-agent-work')") == other
    page.reload()
    page.locator(f'.work-link.is-active[data-id="{other}"]').wait_for()
    saved = json.loads(client.get(url).json()["job"]["plan_json"])
    assert saved["lines"][0]["text"] == "切换作品前的最后一次输入"


def test_changed_script_requires_review_without_losing_the_uploaded_shot(studio, script, editable_script):
    page, address = studio
    client, _, _, url = script
    page.goto(address)
    entry = page.locator('.ma-field [data-cutaway="0"]')
    dialog = page.get_by_role("dialog", name="编辑镜头")
    entry.click()
    dialog.locator('input[type="file"]').set_input_files({
        "name": "截图.png", "mimeType": "image/png", "buffer": picture(),
    })
    image = dialog.locator('img[src*="cutaway-assets"]')
    src = image.get_attribute("src")
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    entry.filter(has_text="1 个镜头").wait_for()
    page.locator("#line-0").fill("接下来打开作品的详情")
    entry.click()
    dialog.locator(".mc-feedback").filter(has_text="保存即确认").wait_for()
    assert image.get_attribute("src") == src
    assert get_lines(client, url)[0]["requires_confirmation"]
    dialog.get_by_role("button", name="保存镜头").click()
    dialog.wait_for(state="hidden")
    page.locator("[data-gap]").wait_for(state="hidden")
    line = get_lines(client, url)[0]
    assert not line["issues"] and not line["requires_confirmation"]
    assert line["shots"][0]["asset_id"] in src
