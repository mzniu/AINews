"""Drive the actual Agent, editor and source API against a disposable local database."""
import os
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.staticfiles import StaticFiles

from api.routes import viral_ref_routes
from services.viral_ref import jobs as viral
from tests.test_media_agent_cutaway_browser import EDGE, application
from tests.test_premium_cutaway_assets import picture
from tests.test_video_remake import BASE, source, studio, read
from tests.test_video_remake_assets import colored
from tests.test_video_remake_compare import editions
from tests.test_video_remake_production import production
from tests.test_video_remake_release import finished
from tests.test_video_remake_storyboard import storyboard
from tests.test_video_remake_styles import personal, samples
from tests.test_video_remake_writing import writer

pytestmark = pytest.mark.skipif(not EDGE.is_file(), reason="set AINEWS_TEST_BROWSER to a local Chromium browser")


@pytest.fixture
def browser(studio, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    app = studio[0].app
    app.include_router(viral_ref_routes.router)
    app.mount("/data", StaticFiles(directory=tmp_path))
    with application(app) as host, pw.sync_playwright() as runtime:
        instance = runtime.chromium.launch(executable_path=str(EDGE), headless=True)
        page = instance.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(host + "/") else r.abort())
        page.route("**/api/digital-human/profiles", lambda r: r.fulfill(json={"profiles": [
            {"name": "我的主播", "id": "host", "avatar_kind": "image", "test_status": "passed",
             "likeness_authorized": True, "preset_voice_id": "晓晓"},
            {"name": "未授权", "id": "unauthorized", "test_status": "passed"},
        ]}))
        page.set_default_timeout(5000)
        yield page, host + "/media-agent"
        instance.close()
        assert not errors


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def check_width(page):
    assert page.locator("#remake-studio").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    assert page.locator("#rm-editor").evaluate("e => e.scrollWidth <= e.clientWidth + 1")


def capture(page, name):
    if folder := os.environ.get("AINEWS_REMAKE_SCREENSHOTS"):
        page.screenshot(path=os.path.join(folder, name + ".png"))


def test_enter_edit_lock_reorder_and_reopen(browser, studio):
    page, address = browser
    client, _, ref = studio
    page.goto(address + "?remake=" + ref["id"])
    page.locator("#rm-create").wait_for()
    assert page.locator("#rm-basis").input_value() == "structure"
    assert "未授权" not in page.locator("#rm-host").inner_text()
    page.locator("#rm-host").select_option("host")
    capture(page, "setup")
    click(page, "创建复刻稿")
    text = page.locator("#rm-text")
    text.wait_for()
    assert not text.input_value()
    url = BASE + "/" + parse_qs(urlparse(page.url).query)["work"][0]
    assert "remake=" not in page.url
    text.fill("我来示范。")
    page.locator("#rm-upload").set_input_files({"name": "自有图.png", "mimeType": "image/png", "buffer": picture()})
    page.wait_for_function("document.querySelector('#rm-draft img[src*=cutaway-assets]')?.naturalWidth > 0")
    assert text.input_value() == "我来示范。"
    click(page, "锁定文案")
    assert text.is_editable() is False
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()
    click(page, "添加段落")
    text.fill("我自己的案例。")
    click(page, "下移")
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 3 版", exact=True).wait_for()
    edit = read(client, url)[0]["remake"]["edit"]
    assert edit["lines"][2]["text"] == "我自己的案例。"
    assert edit["lines"][0]["locks"] == ["text"] and edit["lines"][0]["shots"][0]["kind"] == "asset"
    click(page, "返回作品")
    page.locator('.work-link', has_text="原片复刻").click()
    text.wait_for()
    assert text.input_value() == "我来示范。" and not text.is_editable()
    check_width(page)
    capture(page, "desktop")
    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
    capture(page, "dark")
    page.set_viewport_size({"width": 375, "height": 810})
    check_width(page)
    capture(page, "phone")
    click(page, "仅看待确认")
    assert page.locator("[data-part]").count() == 3
    page.locator("[data-part]").first.click()
    text.fill("手工调整。")
    click(page, "返回作品")
    click(page, "继续编辑")
    assert text.input_value() == "手工调整。"
    click(page, "返回作品")
    click(page, "放弃改动")
    assert not page.locator("#remake-studio").is_visible()


def test_real_source_seek_extract_and_undo(browser, colored):
    page, address = browser
    client, url, _ = colored
    page.goto(address + "?work=" + url.split("/")[-1])
    page.wait_for_function("document.querySelector('#rm-source')?.videoWidth > 0")
    click(page, "取用原片")
    assert page.locator("#rm-in").input_value() == "0.5"
    assert page.locator("#rm-out").input_value() == "1.5"
    click(page, "检查首中尾")
    page.wait_for_function("document.querySelectorAll('#rm-inspect img').length === 3 && "
                           "[...document.querySelectorAll('#rm-inspect img')].every(img => img.naturalWidth > 0)")
    assert not read(client, url)[2].get("cutaway_assets")
    page.wait_for_function("document.querySelector('#rm-inspect').getBoundingClientRect().bottom <= innerHeight + 1")
    capture(page, "inspect")
    click(page, "放大中间帧")
    assert page.locator("#rm-inspect img:visible").count() == 1
    click(page, "缩回中间帧")
    assert page.locator("#rm-inspect img:visible").count() == 3
    page.locator("#rm-out").fill("1.4")
    assert not page.locator("#rm-inspect img").count()
    page.locator("#rm-out").fill("1.5")
    click(page, "截取静音片段")
    page.wait_for_function("document.querySelector('#rm-draft video')?.videoWidth > 0")
    click(page, "仅旁白")
    assert "切回全屏主播" in page.locator("#rm-short").inner_text()
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()
    shot = read(client, url)[0]["remake"]["edit"]["lines"][0]["shots"][0]
    assert shot["kind"] == "asset" and shot["presenter"] == "hidden"
    page.wait_for_function("document.querySelector('#rm-draft video')?.readyState >= 2")
    page.mouse.move(20, 60)
    capture(page, "clip")
    click(page, "撤销保存")
    page.get_by_text("已保存 · 第 3 版", exact=True).wait_for()
    assert read(client, url)[0]["remake"]["edit"]["lines"][0]["shots"][0]["kind"] == "base"


def test_local_import_is_local_only_and_select_reference(browser, studio, monkeypatch):
    page, address = browser
    called = []
    monkeypatch.setattr(viral, "run_reserved", lambda job_id, **kwargs: called.append(kwargs))
    page.goto(address)
    click(page, "复刻原片")
    page.locator("#rm-import").set_input_files({"name": "另一条.mp4", "mimeType": "video/mp4", "buffer": b"new"})
    page.get_by_text("查看拆解进度").wait_for()
    assert called == [{"local_only": True, "resume": True}]
    click(page, "返回作品")
    click(page, "添加参考")
    page.locator("#ref-select").select_option(studio[2]["id"])
    page.locator("#ref-remake").click()
    page.locator("#rm-basis").select_option("owned")
    page.locator("#rm-script").check()
    click(page, "创建复刻稿")
    page.locator('[data-part="1"]').click()
    assert "选择素材。" in page.locator("#rm-text").input_value()
    page.locator("#rm-text").fill("选好素材。点击保存。")
    page.locator("#rm-text").evaluate("e => e.setSelectionRange(5,5)")
    click(page, "从光标拆分")
    assert page.locator("#rm-text").input_value() == "点击保存。"
    click(page, "并入上一段")
    assert page.locator("#rm-text").input_value() == "选好素材。点击保存。"
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()


def test_narration_duration_and_audio_follow_the_selected_part(browser, production, monkeypatch, tmp_path):
    import subprocess

    from services.premium_video import narration
    from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
    from tests.test_video_remake_production import run

    page, address = browser
    client, _, url, _ = production
    for seconds in (2, 3):
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i",
                        f"sine=frequency=550:duration={seconds}", str(tmp_path / f"{seconds}.mp3")], check=True)

    def speak(text, voice):
        seconds = 2 if text.startswith("开场") else 3
        return {"audio_path": str(tmp_path / f"{seconds}.mp3"), "duration": seconds}

    monkeypatch.setattr(narration, "production_backends",
                        lambda rate: {"preset_tts": speak, "clone_tts": None, "transcribe": None})
    run(client, url, "narrate")
    page.goto(address + "?work=" + url.split("/")[-1])
    for part, seconds in enumerate((2, 3)):
        if part:
            page.locator(f'[data-part="{part}"]').click()
        page.wait_for_function("document.querySelector('#rm-listen')?.duration > 0")
        audio = page.locator("#rm-listen")
        assert audio.evaluate("e => e.duration") == pytest.approx(seconds, abs=.1)
        assert audio.evaluate("e => e.paused")
        audio.evaluate("e => e.play()")
        assert not audio.evaluate("e => e.paused")
    page.locator("#rm-text").fill("修改口播后请重新试听")
    assert not page.locator("#rm-listen").count()


def test_preview_and_explicit_export(browser, production):
    page, address = browser
    client, _, url, calls = production
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "生成样片")
    click(page, "开始制作")
    page.locator("video[src*='/remake/preview/']").wait_for()
    assert "lips" not in calls
    click(page, "正式导出")
    assert "lips" not in calls
    assert not page.locator("#rm-regional").count()
    click(page, "确认导出")
    page.get_by_text("成片已通过质检", exact=True).wait_for()
    assert calls[-2:] == ["lips", "render"]
    assert read(client, url)[0]["status"] == "ready"
    click(page, "另存一版")
    click(page, "创建独立副本")
    page.get_by_text("已保存 · 第 1 版", exact=True).wait_for()
    assert url.split("/")[-1] not in page.url and page.locator("#rm-text").is_editable()
    assert page.locator("#rm-export").is_disabled()
    assert read(client, url)[0]["status"] == "ready"


def test_segmented_export_is_optional_and_cancel_does_not_change_default(browser, production):
    from tests.test_video_remake_edit import edit, save
    from tests.test_video_remake_production import run

    page, address = browser
    client, _, url, calls = production
    draft = edit(client, url)
    draft["lines"][1]["shots"][0]["presenter"] = "hidden"
    save(client, url, draft)
    run(client, url, "preview")
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "正式导出")
    option = page.locator("#rm-regional")
    option.wait_for()
    assert not option.is_checked()
    option.check()
    click(page, "继续编辑")
    assert "lips" not in calls
    click(page, "正式导出")
    assert not option.is_checked()
    click(page, "确认导出")
    page.get_by_text("成片已通过质检", exact=True).wait_for()
    assert calls[-2:] == ["lips", "render"]


def test_personal_rewrite_is_reviewable_and_optional(browser, writer, studio):
    from tests.test_video_remake import create
    client, calls, result = writer
    page, address = browser
    url = create(studio, profile_id="host")
    result["changes"] = [
        {"id": "part-1", "text": "怎么完成操作？"},
        {"id": "part-2", "text": "这句不采用。"},
        {"id": "part-2", "add_after": True, "text": "这里对比一下。", "quote": "我拿了两次录屏对比。"},
    ]
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "按我的风格改稿")
    page.locator("#rw-instruction").fill("以提问开场，补一个对比。")
    page.locator("#rw-facts").fill("我拿了两次录屏对比。")
    page.locator("#rw-preference").select_option("voice")
    page.locator("#rw-book").select_option("book")
    click(page, "核对发送内容")
    page.get_by_text("确认发送并生成建议", exact=True).wait_for()
    assert not calls
    click(page, "确认发送并生成建议")
    page.get_by_text("这句不采用。", exact=True).wait_for()
    page.locator("[data-change]").nth(1).uncheck()
    assert len(calls) == 1
    capture(page, "writing")
    click(page, "应用所选修改")
    assert page.locator("#rm-text").input_value() == "怎么完成操作？"
    assert read(client, url)[0]["remake"]["version"] == 1
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()
    draft = read(client, url)[0]["remake"]["edit"]
    assert draft["writing"]["playbook_id"] == "book" and draft["writing"]["preference"] == "voice"
    assert len(draft["lines"]) == 5 and not draft["lines"][1]["text"]
    assert draft["lines"][2]["text"] == "这里对比一下。"
    click(page, "撤销保存")
    page.get_by_text("已保存 · 第 3 版", exact=True).wait_for()
    assert not read(client, url)[0]["remake"]["edit"]["writing"]["playbook_id"]


def test_local_script_skips_locks_and_supports_cancel(browser, writer, studio):
    from tests.test_video_remake import create
    from tests.test_video_remake_edit import edit, save

    page, address = browser
    client, calls, _ = writer
    url = create(studio, profile_id="host")
    data = edit(client, url)
    data["lines"][1].update(text="固定演示", locks=["text"])
    save(client, url, data)
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "按我的风格改稿")
    page.locator("#rw-facts").fill("这次取消")
    click(page, "按行填入 · 仅本机")
    click(page, "返回分镜")
    assert not page.locator("#rm-text").input_value()
    click(page, "按我的风格改稿")
    page.locator("#rw-facts").fill("我的开头\n\n对比一下\n原样结尾")
    click(page, "按行填入 · 仅本机")
    page.locator("[data-change]").last.uncheck()
    click(page, "应用所选修改")
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 3 版", exact=True).wait_for()
    assert [p["text"] for p in edit(client, url)["lines"]] == ["我的开头", "固定演示", "对比一下", ""]
    assert not calls


def test_release_is_deliberate_and_cancellable(browser, finished):
    from src.db.models.publishing import PublishJob

    page, address = browser
    _, factory, url = finished
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "准备发布")
    account = page.locator("#rm-account")
    account.wait_for()
    assert not account.input_value()
    account.select_option("demo")
    page.locator("#rm-post-title").fill("演示成片")
    click(page, "加入发布队列")
    click(page, "继续编辑")
    with factory() as db:
        assert db.query(PublishJob).count() == 0
    click(page, "加入发布队列")
    click(page, "确认加入队列")
    page.get_by_text("已加入发布队列", exact=True).wait_for()
    with factory() as db:
        assert db.query(PublishJob).one().title == "演示成片"


def test_storyboard_review_cancel_batch_save_and_undo(browser, storyboard):
    from tests.test_video_remake_edit import edit

    page, address = browser
    client, url, shared = storyboard
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "整片画面建议")
    page.wait_for_function("document.querySelector('#rm-board img')?.naturalWidth > 0")
    assert page.locator("#rb-apply").is_disabled()
    assert not page.locator("#rm-board input:checked").count()
    page.locator("#rb-version").fill("V2.3")
    click(page, "重新匹配")
    page.get_by_text("版本相同", exact=False).first.wait_for()
    picks = page.locator("#rm-board [data-pick]")
    assert picks.count() == 2
    picks.first.check()
    capture(page, "storyboard")
    page.set_viewport_size({"width": 375, "height": 800})
    assert page.locator("#rm-board").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    capture(page, "storyboard-narrow")
    click(page, "返回分镜")
    assert edit(client, url)["version"] == 2 and not read(client, url)[2].get("cutaway_assets")
    page.set_viewport_size({"width": 1440, "height": 900})
    click(page, "整片画面建议")
    picks.first.check()
    picks.last.check()
    click(page, "应用并保存 2 个镜头")
    page.get_by_text("已保存 · 第 3 版", exact=True).wait_for()
    work, _, pack = read(client, url)
    assert len(pack["cutaway_assets"]) == 1 and pack["cutaway_assets"][0]["library"]["id"] == shared["id"]
    assert work["remake"]["edit"]["lines"][1]["shots"][0]["presenter"] == "hidden"
    click(page, "撤销保存")
    page.get_by_text("已保存 · 第 4 版", exact=True).wait_for()
    assert edit(client, url)["lines"][1]["shots"][0]["kind"] == "base"


def test_full_size_candidate_preserves_selection_and_playhead_without_editing(browser, colored, storyboard):
    from tests.test_video_remake_library import upload

    page, address = browser
    client, url, _ = storyboard
    upload(client, url, "保存按钮录屏.mp4", colored[2].read_bytes())
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "整片画面建议")
    page.locator("#rb-filter").check()
    choice = page.locator("#rm-board .rb-choice").filter(has=page.locator("video")).first
    choice.locator("input").check()
    page.wait_for_function("document.querySelector('#rm-board video')?.readyState >= 1")
    choice.locator("video").evaluate("v => v.currentTime = 0.75")
    choice.get_by_role("button", name="放大预览").click()
    page.wait_for_function("document.querySelector('#rm-zoom video')?.readyState >= 2")
    movie = page.locator("#rm-zoom video")
    assert movie.evaluate("v => v.muted && v.controls && Math.abs(v.currentTime - .75) < .02")
    assert movie.bounding_box()["height"] > choice.locator("video").bounding_box()["height"] * 2
    movie.evaluate("v => v.currentTime = 1.25")
    click(page, "关闭预览")
    page.locator("#rm-zoom").wait_for(state="detached")
    assert choice.locator("video").evaluate("v => v.paused && Math.abs(v.currentTime - 1.25) < .02")
    assert page.locator("#rb-filter").is_checked() and choice.locator("input").is_checked()
    click(page, "返回分镜")
    page.get_by_text("本稿素材 · 1 份").click()
    page.locator("#rm-editor .rm-asset").get_by_role("button", name="放大预览").click()
    page.wait_for_function("document.querySelector('#rm-zoom video')?.readyState >= 2")
    page.keyboard.press("Escape")
    page.locator("#rm-zoom").wait_for(state="detached")
    assert page.locator("#remake-studio").is_visible()
    assert read(client, url)[0]["remake"]["edit"]["version"] == 2


def test_storyboard_jump_to_permitted_clip_never_copies_the_source(browser, studio):
    from tests.test_video_remake import RIGHTS, create

    page, address = browser
    client, _, _ = studio
    url = create(studio, rights={**RIGHTS, "start_sec": 6, "end_sec": 11}, profile_id="host")
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "整片画面建议")
    click(page, "检查原片 6–11 秒")
    assert page.locator("#rm-in").input_value() == "6"
    assert page.locator("#rm-out").input_value() == "11"
    assert page.locator('[data-part="1"]').get_attribute("aria-pressed") == "true"
    assert not read(client, url)[2].get("cutaway_assets")


def test_personal_library_is_opt_in_and_previewable_across_works(browser, studio):
    from tests.test_video_remake import create

    page, address = browser
    first, second = create(studio, profile_id="host"), create(studio, profile_id="host")
    page.goto(address + "?work=" + first.split("/")[-1])
    page.locator("#rm-upload").set_input_files({"name": "个人截屏.png", "mimeType": "image/png", "buffer": picture()})
    click(page, "加入我的素材")
    page.locator("#rl-name").fill("保存按钮")
    page.locator("#rl-product").fill("2.3")
    page.locator("#rl-tags").fill("操作，保存")
    assert page.locator("#rl-confirm").is_disabled()
    page.locator("#rl-rights").check()
    click(page, "确认入库")
    page.get_by_text("已加入我的素材", exact=True).wait_for()
    click(page, "返回分镜")
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()
    page.goto(address + "?work=" + second.split("/")[-1])
    page.locator("#rm-text").fill("点击保存按钮。")
    click(page, "我的素材")
    page.wait_for_function("document.querySelector('#rl-results img')?.naturalWidth > 0")
    page.locator("#rl-version").fill("2.3")
    click(page, "查找素材")
    page.get_by_text("版本相同", exact=False).first.wait_for()
    capture(page, "library")
    page.locator("#rl-results img").click()
    page.wait_for_function("document.querySelector('#rm-zoom img')?.naturalWidth > 0")
    page.set_viewport_size({"width": 375, "height": 810})
    assert page.locator("#rm-zoom").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    page.keyboard.press("Escape")
    page.locator("#rm-zoom").wait_for(state="detached")
    assert page.locator("#rl-version").input_value() == "2.3"
    click(page, "使用此素材")
    page.wait_for_function("document.querySelector('#rm-draft img[src*=cutaway-assets]')?.naturalWidth > 0")
    assert page.locator("#rm-text").input_value() == "点击保存按钮。"
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()
    assert read(studio[0], second)[2]["cutaway_assets"][0]["library"]["name"] == "保存按钮"


def test_style_versions_preview_selected_history_and_never_auto_apply(browser, personal, studio, writer):
    client, url, root = personal
    samples(studio[1])
    page, address = browser
    page.goto(address + "?work=" + url.split("/")[-1])
    page.locator("#rm-text").fill("已经写好的提问？")
    click(page, "锁定文案")
    click(page, "个人风格")
    page.locator("#rs-account").select_option("demo")
    page.locator("#rs-samples summary").click()
    assert page.locator("#rs-list input").count() == 3, page.locator("#rm-styles").inner_text()
    page.locator("#rs-list input").first.wait_for()
    for box in page.locator("#rs-list input").all():
        box.check()
    click(page, "提炼所选作品")
    page.wait_for_function("document.querySelector('#rs-voice').value.includes('提问')")
    page.locator("#rs-name").fill("提问式短教程")
    page.locator("#rs-avoid").fill("拒绝夸张表达")
    assert not client.get(root, params={"account_id": "demo"}).json()["styles"]
    click(page, "保存新风格")
    page.get_by_text("已保存第 1 版，尚未应用到本片。", exact=True).wait_for()
    assert not read(client, url)[1].get("personal_style")
    capture(page, "style")
    click(page, "应用到本片")
    assert page.locator("#rm-text").input_value() == "已经写好的提问？"
    assert not page.locator("#rm-text").is_editable()
    click(page, "保存草稿")
    page.get_by_text("已保存 · 第 2 版", exact=True).wait_for()
    work, plan, _ = read(client, url)
    assert plan["personal_style"]["name"] == "提问式短教程"
    assert work["remake"]["edit"]["video_style"]["caption"] == "large"
    click(page, "按我的风格改稿")
    click(page, "核对发送内容")
    page.locator("#rw-checklist").get_by_text("拒绝夸张表达", exact=False).wait_for()
    assert not writer[1]
    click(page, "返回分镜")
    click(page, "撤销保存")
    page.get_by_text("已保存 · 第 3 版", exact=True).wait_for()
    assert not read(client, url)[1].get("personal_style")
    assert len(client.get(root, params={"account_id": "demo"}).json()["styles"]) == 1


def test_select_library_hints_for_writing_with_no_automatic_replacement(browser, writer, studio):
    from tests.test_video_remake import create
    from tests.test_video_remake_library import share, upload

    client, calls, result = writer
    page, address = browser
    url = create(studio, profile_id="host")
    share(client, url, upload(client, url), name="保存录屏").raise_for_status()
    page.goto(address + "?work=" + url.split("/")[-1])
    click(page, "按我的风格改稿")
    page.locator("#rw-visuals summary").click()
    page.locator("#rw-keyword").fill("保存")
    click(page, "查找可用画面")
    page.locator("#rw-options input").check()
    page.locator("#rw-facts").fill("保存后可以重新打开。")
    click(page, "核对发送内容")
    page.locator("#rw-checklist").get_by_text("保存录屏", exact=False).wait_for()
    assert not calls
    result["changes"] = [{"id": "part-1", "text": "保存后重新打开。", "need": "保存录屏"}]
    click(page, "确认发送并生成建议")
    click(page, "应用所选修改")
    assert "保存录屏" in calls[0]
    assert page.locator("#rm-need").input_value() == "保存录屏"
    click(page, "我的素材")
    click(page, "使用此素材")
    page.wait_for_function("document.querySelector('#rm-draft img')?.naturalWidth > 0")
    assert page.locator("#rm-text").input_value() == "保存后重新打开。"


def test_compare_editions_filters_account_window_and_marks_missing_values(browser, editions, finished):
    page, address = browser
    page.goto(address + "?work=" + finished[2].split("/")[-1])
    click(page, "版本对比")
    page.locator("#rc-account").select_option("demo")
    page.locator("#rc-window").select_option("24h")
    page.locator("#rc-table").get_by_text("0%", exact=True).first.wait_for()
    table = page.locator("#rc-table").inner_text()
    assert "版本 a" in table and "版本 other" not in table and "简洁版" in table and "新版素材" in table
    assert "—" in table and "999" not in table
    capture(page, "compare")
    page.locator("#rc-account").select_option("second")
    assert "版本 a" not in page.locator("#rc-table").inner_text()
    page.set_viewport_size({"width": 375, "height": 800})
    assert page.locator("#rm-compare").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    click(page, "返回分镜")
    assert not page.locator("#rm-compare").is_visible()


def test_preview_scrubbing_selects_the_actual_shot_without_remounting(browser, production, monkeypatch):
    import subprocess
    from services.premium_video import render_props
    from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
    from tests.test_video_remake_edit import edit, save
    from tests.test_video_remake_production import run

    def video(props, output, **kwargs):
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i",
                        "color=c=blue:r=24:d=25:s=64x96", "-c:v", "libx264", str(output)], check=True)

    page, address = browser
    client, factory, url, _ = production
    data = edit(client, url)
    data["lines"][1]["shots"].append({"kind": "base", "presenter": "hidden"})
    save(client, url, data)
    monkeypatch.setattr(render_props, "render_narrated_cut", video)
    run(client, url, "preview")
    page.goto(address + "?work=" + url.split("/")[-1])
    page.wait_for_function("document.querySelector('#rm-result')?.readyState >= 1")
    page.evaluate("window.sample = document.querySelector('#rm-result'); window.sample.currentTime = 10.5")
    page.locator('[data-part="1"][aria-pressed=true]').wait_for()
    assert page.locator('[data-do=shot][data-index="1"]').get_attribute("aria-pressed") == "true"
    click(page, "镜头 1")
    assert page.evaluate("window.sample.currentTime") == pytest.approx(6.3, abs=1/24)
    click(page, "镜头 2")
    assert page.evaluate("window.sample === document.querySelector('#rm-result')")
    assert page.evaluate("window.sample.currentTime") == pytest.approx(9.45, abs=1/24)
    # Editing a sentence must pause the playhead. A late seeked event should not
    # replace the focused editor, even before the first IME keystroke arrives.
    page.evaluate("window.sample.play()")
    page.locator("#rm-text").focus()
    assert page.evaluate("window.sample.paused")
    page.evaluate("window.sample.currentTime = 19")
    page.wait_for_function("!window.sample.seeking")
    assert page.evaluate("document.activeElement.id") == "rm-text"
    page.keyboard.insert_text("新增内容。")
    assert page.locator('[data-part="1"]').get_attribute("aria-pressed") == "true"
    click(page, "保存草稿")
    page.locator("#rm-save:disabled").wait_for()
    assert "新增内容。" in edit(client, url)["lines"][1]["text"]
