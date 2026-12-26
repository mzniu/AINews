"""Exercise saved video methods with real API, editor state and browser controls."""
import json

from tests.test_media_agent_cutaway_browser import (studio, editable_script, pytestmark, script, draft)
from tests.test_premium_video_recipes import create, source, LIB


def fits(page):
    assert page.locator("dialog[open]").evaluate(
        "el => el.scrollWidth <= el.clientWidth + 1 && el.getBoundingClientRect().right <= innerWidth"
        " && [...el.querySelectorAll('button,select,input')].filter(n=>n.offsetWidth).every(n=>"
        " n.getBoundingClientRect().left >= 0 && n.getBoundingClientRect().right <= innerWidth + 1)")


def test_from_analysis_adjust_and_reuse_then_keep_pinned_after_archive(studio, script, source):
    page, address = studio
    client, factory, key, url = script
    source["blueprint"]["style"] = {"preset": "signal"}
    page.route("**/api/viral-ref/jobs/*", lambda route: route.fulfill(json=source))
    page.goto(address.split("?")[0] + "?reference=" + source["id"] + "&save_recipe=1")
    dialog = page.get_by_role("dialog")
    name = dialog.get_by_label("打法名称")
    name.fill('测评 <新> "样式"')
    assert dialog.locator('[value="signal"]').is_checked()
    dialog.get_by_label("目标秒数").fill("55")
    dialog.get_by_label("开场方式").select_option("question")
    dialog.get_by_label("语速建议").select_option("fast")
    dialog.get_by_label("第 1 段权重").fill("2")
    dialog.get_by_label("第 2 段权重").fill("3")
    dialog.get_by_text("22 秒", exact=True).first.wait_for()
    fits(page)
    dialog.get_by_role("button", name="保存打法", exact=True).click()
    dialog.get_by_text("提问开场", exact=False).first.wait_for()
    item = client.get(LIB).json()["items"][0]
    assert item["shots"][0]["end"] == 22 and item["video_style"]["preset"] == "signal"
    assert "逐字稿" not in dialog.inner_text()
    dialog.get_by_role("button", name="选其他资讯").click()
    page.locator("#ref-options[data-recipe]").wait_for()
    page.locator("#ma-search").wait_for()
    page.locator("#ref-close").click()
    page.goto(address)
    page.locator("#line-0").wait_for()
    page.locator("#draft").fill("@打法")
    dialog.get_by_label("搜索视频打法").fill("不存在")
    dialog.get_by_text("没有匹配的打法").wait_for()
    dialog.get_by_label("搜索视频打法").fill("测评")
    page.set_viewport_size({"width": 375, "height": 740})
    fits(page)
    dialog.get_by_label("本次目标秒数").fill("90")
    dialog.get_by_role("button", name="绑定当前作品").click()
    panel = page.locator("#panel-reference")
    panel.get_by_text("视频打法 · 目标 90 秒").wait_for()
    assert "undefined" not in panel.inner_html() and "第 1 版" in panel.inner_text()
    assert page.locator("#line-0").input_value() == "先来看看"
    assert page.locator("#draft").input_value() == ""
    page.locator("#start-recipes").click()
    dialog.get_by_role("button", name="编辑打法").click()
    name.fill("升级版")
    fits(page)
    dialog.get_by_role("button", name="保存为第 2 版").click()
    dialog.get_by_text("升级版", exact=True).first.wait_for()
    dialog.get_by_role("button", name="归档", exact=True).click()
    dialog.get_by_role("button", name="确认归档").click()
    dialog.get_by_text("还没有视频打法").wait_for()
    page.keyboard.press("Escape")
    page.reload()
    panel.get_by_text('测评 <新> "样式"', exact=True).wait_for()
    assert not panel.locator("a[href*='viral-ref']").count()
    assert client.get(LIB).json()["items"] == []
    assert not client.get(url).json()["messages"]


def test_style_change_and_save_work_wait_for_valid_edits(studio, script, editable_script):
    page, address = studio
    client, _, key, url = script
    page.goto(address)
    field = page.locator("#line-0")
    field.fill("")
    page.locator("#recipe-save").click()
    page.locator("#line-error-0").filter(has_text="缺少").wait_for()
    assert not page.get_by_role("dialog").count()
    field.fill("改过的开场句")
    page.locator("#style-edit").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("暖色聚焦", exact=True).click()
    dialog.get_by_label("字幕尺寸").select_option("large")
    dialog.get_by_label("画面入场").select_option("soft")
    dialog.get_by_role("button", name="应用样式").click()
    page.locator("#style-edit").filter(has_text="暖色聚焦").wait_for()
    assert field.input_value() == "改过的开场句"
    page.locator("#recipe-save").click()
    dialog.get_by_label("打法名称").fill("创作测试")
    dialog.get_by_role("button", name="保存打法", exact=True).click()
    dialog.get_by_role("button", name="用当前资讯另建").wait_for()
    saved = client.get(LIB).json()["items"][0]
    assert saved["video_style"] == {"preset": "ember", "caption": "large", "transition": "soft"}
    assert "改过的开场句" not in str(saved)
    dialog.get_by_role("button", name="用当前资讯另建").click()
    page.locator("#panel-reference").get_by_text("创作测试", exact=True).wait_for()
    assert page.locator(".work-link.is-active").get_attribute("data-id") != key
    assert "改过的开场句" in json.loads(client.get(url).json()["job"]["plan_json"])["lines"][0]["text"]
    page.reload()
    page.locator("#panel-reference").get_by_text("创作测试", exact=True).wait_for()


def test_save_from_analysis_is_a_one_time_action_without_implicitly_binding(studio, source):
    page, address = studio
    page.route("**/api/viral-ref/jobs/*", lambda route: route.fulfill(json=source))
    page.goto(address.split("?")[0] + "?from=radar&reference=" + source["id"] + "&save_recipe=1#section")
    page.get_by_label("打法名称").wait_for()
    page.keyboard.press("Escape")
    assert not page.locator("#ref-options").count()
    assert page.url.endswith("?from=radar#section")
    page.reload()
    assert not page.locator("dialog[open], #ref-options").count()


def test_recipe_follows_topic_search_and_pasted_source_in_both_modes(studio, script, source, monkeypatch):
    from api.routes import media_agent_routes

    def no_network(*args, **kwargs):
        raise AssertionError("an existing local article must not trigger a network request")

    monkeypatch.setattr(media_agent_routes, "fetch_page", no_network)
    page, address = studio
    client, _, key, _ = script
    item = create(client)
    page.goto(address + "&from=library#section")
    page.locator("#line-0").wait_for()
    keys = {key}
    for mode in ("digital_human_news", "narrated_cut"):
        page.locator("#production-mode").select_option(mode)
        page.locator("#draft").fill("＠打法 测评")
        page.locator("#draft").press("Enter")
        dialog = page.get_by_role("dialog")
        assert dialog.get_by_label("搜索视频打法").input_value() == "测评"
        dialog.get_by_label("本次目标秒数").fill("53")
        dialog.get_by_role("button", name="选其他资讯").click()
        page.locator("#ma-search").wait_for()
        if mode == "digital_human_news":
            page.get_by_label("按标题搜索资讯").fill("精品")
            with page.expect_response("**/media-agent/articles?*"):
                page.get_by_role("button", name="搜索资讯", exact=True).click()
            page.locator("#starter-results .pick", has_text="精品稿").click()
        else:
            page.locator("#start-paste").click()
            page.locator("#draft").fill("https://premium.example/a")
            page.locator("#draft").press("Enter")
        page.locator("#panel-reference").get_by_text("视频打法 · 目标 53 秒").wait_for()
        page.wait_for_function("ids => !ids.includes(document.querySelector('.work-link.is-active')?.dataset.id)"
                               " && !!document.querySelector('.work-link.is-active')", arg=list(keys))
        new_id = page.locator(".work-link.is-active").get_attribute("data-id")
        assert page.url.endswith(f"?work={new_id}&from=library#section")
        job = client.get(f"/api/premium-videos/{new_id}").json()["job"]
        assert job["production_mode"] == mode
        assert json.loads(job["materials_json"])["reference"]["recipe_id"] == item["id"]
        assert not page.locator("#ref-options, #ma-search").count()
        keys.add(new_id)
        page.reload()
        page.locator(f'.work-link.is-active[data-id="{new_id}"]').wait_for()
        page.locator("#panel-reference").get_by_text(item["name"], exact=True).wait_for()


def test_recipe_editor_locks_values_during_write_and_recovers_after_error(studio, script):
    page, address = studio
    page.goto(address)
    page.locator("#recipe-save").click()
    dialog = page.get_by_role("dialog")
    name = dialog.get_by_label("打法名称")
    save = dialog.get_by_role("button", name="保存打法", exact=True)
    save.click()
    assert name.is_enabled() and not name.evaluate("n=>n.checkValidity()")
    name.fill("保留修改")
    posts = []
    page.route("**/premium-videos/video-recipes", lambda route: posts.append(route), times=1)
    with page.expect_request("**/premium-videos/video-recipes"):
        save.click()
    assert name.is_disabled() and dialog.get_by_label("开场方式").is_disabled()
    page.keyboard.press("Escape")
    assert dialog.is_visible()
    posts[0].fulfill(status=409, json={"detail": "名称重复"})
    dialog.get_by_role("alert").filter(has_text="名称重复").wait_for()
    assert name.is_enabled() and name.input_value() == "保留修改" and save.is_enabled()
    name.fill("换个名称")
    save.click()
    dialog.get_by_text("换个名称", exact=True).first.wait_for()


def test_reordered_shots_in_another_editor_cannot_take_old_recipe_weights(studio, script):
    from tests.test_premium_cutaways import BASE, NEED, get_lines, put

    page, address = studio
    client, _, _, url = script
    assert put(client, url, get_lines(client, url)[0], [BASE, NEED]).status_code == 200
    page.goto(address)
    page.locator("#recipe-save").click()
    dialog = page.get_by_role("dialog")
    name = dialog.get_by_label("打法名称")
    name.fill("先讲再演示")
    dialog.get_by_label("目标秒数").fill("60")
    dialog.get_by_label("表达语气").select_option("brisk")
    dialog.get_by_text("暖色聚焦", exact=True).click()
    dialog.get_by_label("第 1 段权重").fill("5")
    assert put(client, url, get_lines(client, url)[0], [NEED, BASE]).status_code == 200
    with page.expect_response("**/premium-videos/video-recipes") as pending:
        dialog.get_by_role("button", name="保存打法", exact=True).click()
    assert pending.value.status == 409
    dialog.get_by_role("alert").filter(has_text="镜头安排已变化").wait_for()
    assert client.get(LIB).json()["items"] == []
    assert name.input_value() == "先讲再演示"
    dialog.get_by_role("button", name="重新读取分段").click()
    dialog.locator(".vr-timing li").first.get_by_text(NEED["need"]).wait_for()
    assert name.input_value() == "先讲再演示"
    assert dialog.get_by_label("第 1 段权重").input_value() == "3"
    assert dialog.locator(".vr-timing li output").first.inner_text() == "22.5 秒"
    dialog.get_by_role("button", name="保存打法", exact=True).click()
    dialog.get_by_text("先讲再演示", exact=True).first.wait_for()
    item, = client.get(LIB).json()["items"]
    assert item["shots"][0]["method"] == NEED["need"] and "work_version" not in item
    assert item["direction"]["tone"] == "brisk" and item["video_style"]["preset"] == "ember"
    assert item["shots"][0]["end"] == 22.5 and item["target_sec"] == 60


def test_attaching_recipe_does_not_open_stale_edition_or_submit_chat(studio, script, source):
    page, address = studio
    client = script[0]
    item = create(client)
    page.goto(address)
    page.locator("#line-0").wait_for()
    page.locator("#start-recipes").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="绑定当前作品").wait_for()
    client.delete(f"{LIB}/{item['id']}")
    dialog.get_by_role("button", name="绑定当前作品").click()
    dialog.get_by_role("alert").filter(has_text="重新选择").wait_for()
    page.keyboard.press("Escape")
    assert page.locator("#line-0").input_value() == "先来看看"
    assert not client.get(script[3]).json()["messages"]


def test_review_by_window_from_library_and_work_with_real_snapshots(studio, script, source, monkeypatch, tmp_path):
    from tests.test_premium_video_review import release, metric
    from tests.test_premium_publish_task import _account

    # This module may have imported the path helper before the draft fixture replaced it.
    monkeypatch.setattr("services.publishing.path_guard.get_data_dir", lambda: tmp_path)
    page, address = studio
    client, factory, _, _ = script
    item = create(client)
    with factory() as db:
        _account(db, "acc", "douyin", "测评 <主号>")
        job, post = release(db, item, "d")
        metric(db, post, 27, 123, 0)
        metric(db, post, 53, 440, 62.3)
        key = job.id
    page.goto(address.split("?")[0] + "?work=" + key)
    page.locator("#work-review").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("62.3%", exact=True).first.wait_for()
    assert "测评 <主号>" in dialog.inner_text() and "科技产品测评" in dialog.inner_text()
    assert "浅色专栏" in dialog.inner_text()
    dialog.get_by_role("button", name="满 24 小时").click()
    dialog.get_by_text("123", exact=True).first.wait_for()
    assert "0%" in dialog.inner_text() and "—" in dialog.inner_text()
    page.set_viewport_size({"width": 360, "height": 780})
    page.evaluate("AINewsTheme.apply('dark')")
    fits(page)
    dialog.get_by_role("button", name="满 72 小时").click()
    dialog.get_by_text("还没有满 72 小时的同步记录", exact=False).wait_for()
    assert dialog.get_by_role("link", name="同步发布数据").get_attribute("href") == "/publish-metrics"
    page.keyboard.press("Escape")
    page.locator("#start-recipes").click()
    dialog.get_by_role("button", name="发布复盘").click()
    dialog.get_by_text("62.3%", exact=True).first.wait_for()
    assert "中位数" in dialog.inner_text() and "1 条" in dialog.inner_text()
    fits(page)
    dialog.get_by_role("button", name="调整下一版").click()
    assert dialog.get_by_label("打法名称").input_value() == item["name"]
    assert len(client.get(LIB).json()["items"]) == 1
    page.keyboard.press("Escape")
    with factory() as db:
        other = create(client, name="另一套打法")
        _, disputed = release(db, other, "e", post_id="post-d")
        metric(db, disputed, 27, 987)
    page.locator("#work-review").click()
    dialog.get_by_text("同一平台作品关联了不同打法版本", exact=False).wait_for()
    assert "0 条样本" in dialog.inner_text() and "1 条归属有冲突" in dialog.inner_text()
    assert "987" not in dialog.inner_text()


def test_empty_review_does_not_publish_or_start_a_sync(studio):
    page, address = studio
    requests = []
    page.goto(address)
    page.locator("#work-review").wait_for()
    page.on("request", lambda req: requests.append(req.method))
    page.locator("#work-review").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("还没有关联的发布任务").wait_for()
    assert dialog.get_by_role("link", name="查看发布队列").get_attribute("href") == "/publish-queue"
    assert all(m == "GET" for m in requests)
