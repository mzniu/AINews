"""Measure the stock React captions with Chromium's actual font metrics."""
import json
import shutil
import subprocess

import pytest

from tests.test_media_agent_cutaway_browser import EDGE, ROOT, pytestmark


@pytest.fixture(scope="module")
def stage(tmp_path_factory):
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    project = ROOT / "remotion"
    if not shutil.which("node") or not (project / "node_modules/esbuild").is_dir():
        pytest.skip("install Remotion dependencies to run the layout check")
    root = tmp_path_factory.mktemp("caption-stage")
    # Keep React and both real compositions. Control just the clock and media elements.
    stub = root / "clock.js"
    stub.write_text("""
        export const useCurrentFrame = () => window.frame;
        export const useVideoConfig = () => ({fps: 25, durationInFrames: 100, width: 1080, height: 1920});
        export const AbsoluteFill = 'div', Sequence = 'div', Freeze = 'div', Img = 'img';
        export const Audio = () => null, Gif = Audio, OffthreadVideo = Audio;
        export const staticFile = value => value, spring = () => 1, interpolate = () => 1;
        export const Easing = {out: () => null, cubic: null};
    """, "utf-8")
    entry = """
        import React from 'react';
        import {createRoot} from 'react-dom/client';
        import {flushSync} from 'react-dom';
        import {NarratedCut} from './src/compositions/NarratedCut';
        import {DigitalHumanNews} from './src/compositions/DigitalHumanNews';
        const root = createRoot(document.getElementById('mount'));
        window.show = (frame, mode, props) => {
            window.frame = frame;
            const Component = mode === 'digital' ? DigitalHumanNews : NarratedCut;
            flushSync(() => root.render(<Component {...props} />));
        };
    """
    js = root / "check.js"
    options = {"bundle": True, "outfile": str(js), "alias": {"remotion": str(stub), "@remotion/gif": str(stub)},
               "stdin": {"contents": entry, "resolveDir": str(project), "loader": "tsx"},
               "define": {"process.env.NODE_ENV": '"production"'}}
    subprocess.run(["node", "-e", "require('esbuild').buildSync(" + json.dumps(options) + ")"],
                   cwd=project, check=True, timeout=30)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=str(EDGE), headless=True)
        page = browser.new_page(viewport={"width": 1080, "height": 1920})
        page.set_content('<body style="margin:0"><main id="mount"></main></body>')
        page.add_script_tag(path=js)
        yield page
        browser.close()


STYLE = {"preset": "paper", "transition": "cut", "caption": "large"}


def test_digital_caption_size_returns_to_default_when_style_is_cleared(stage):
    props = {"clips": [{"start": 0, "duration": 4, "text": "短句"}]}
    standard = {**STYLE, "caption": "standard"}
    for style, expected in [(None, "52px"), (standard, "52px"), (STYLE, "62px"), (None, "52px")]:
        stage.evaluate("props => show(12, 'digital', props)", {**props, "videoStyle": style})
        caption = stage.locator("[data-video-caption]")
        assert caption.is_visible()
        assert caption.evaluate("el => getComputedStyle(el).fontSize") == expected


@pytest.mark.parametrize("mode", ["digital", "sentence", "words"])
@pytest.mark.parametrize("caption", [
    "中英文混排，开头是 Windows 的使用技巧，中间是 VeryLongUnbrokenProductName2026，再确认这一句完整显示。",
    "关键位置👩🏽‍💻和组合字符e\u0301，还有表情👨‍👩‍👧‍👧" * 5 + "，请保留结尾。",
    "这个有超长的全角标点" + "？！」" * 14 + "下一步，保留全文。",
], ids=["latin", "graphemes", "punctuation"])
def test_styled_pages_fit_two_lines_and_never_lose_the_tail(stage, caption, mode):
    props = {"videoStyle": STYLE, "captions": mode, "clips": [{
        "start": 0, "duration": 4, "caption": caption, "text": "解说", "visual": {"type": "card", "text": "画面"},
    }]}
    pages = stage.evaluate("""([mode, props]) => {
        const result = [];
        for (let f = 0; f < 100; f += 2) {
            show(f, mode, props);
            const el = document.querySelector('[data-video-caption]');
            if (!el) throw Error('missing caption');
            const cl = getComputedStyle(el);
            if (result.at(-1)?.text === el.textContent) continue;
            result.push({text: el.textContent, width: el.scrollWidth - el.clientWidth,
                height: el.scrollHeight - el.clientHeight,
                lines: (el.scrollHeight - parseFloat(cl.paddingTop) - parseFloat(cl.paddingBottom)) / parseFloat(cl.lineHeight)});
        }
        return result;
    }""", [mode, props])
    assert len(pages) > 1
    assert all(p["width"] <= 1 and p["height"] <= 1 and p["lines"] <= 2.05 for p in pages), pages
    assert "".join(p["text"] for p in pages).replace("\n", "") == caption
    # A line or page boundary must not separate a combining mark or family emoji.
    lines = [line for p in pages for line in p["text"].split("\n")]
    assert all(not line.startswith(("\u200d", "\u0301", "🏽")) and not line.endswith("\u200d") for line in lines)
    assert sum(line.count("👨‍👩‍👧‍👧") for line in lines) == caption.count("👨‍👩‍👧‍👧")


def test_style_can_keep_an_explicit_shot_transition_and_caption_off(stage):
    props = {"captions": "off", "videoStyle": STYLE, "clips": [
        {"start": 0, "duration": 2, "text": "第一段"},
        {"start": 2, "duration": 2, "text": "第二段", "transition_in": "slide"}]}
    stage.evaluate("props => show(52, 'sentence', props)", props)
    assert stage.locator('[style*="translateX("]').count() >= 1
    assert not stage.locator("[data-video-caption]").count()
    props["videoStyle"] = {**STYLE, "transition": "soft"}
    stage.evaluate("props => show(52, 'sentence', props)", props)
    assert not stage.locator('[style*="translateX("]').count()


def test_word_highlight_stays_in_view_with_long_neighboring_tokens(stage):
    words = [{"start": i / 2, "end": (i + 1) / 2, "text": f"这是第{i}个长词组"} for i in range(8)]
    props = {"captions": "words", "videoStyle": STYLE, "clips": [
        {"start": 0, "duration": 4, "text": "".join(w["text"] for w in words), "words": words}]}
    stage.evaluate("props => show(54, 'sentence', props)", props)
    active = stage.get_by_text(words[4]["text"], exact=True)
    assert active.is_visible()
    assert active.evaluate("el => el.style.transform === 'scale(1.08)'")
    assert active.evaluate("""el => {
        const plate = el.parentElement, style = getComputedStyle(plate);
        return plate.scrollWidth <= plate.clientWidth && plate.offsetHeight <= 2 * parseFloat(style.lineHeight) + 30;
    }""")


def test_styled_card_keeps_narration_and_balances_short_final_title_line(stage):
    title = "一句口播，如何切换多个镜头？"
    line = "说到一半也可以换画面，口播字幕要跟着声音走。"
    props = {"captions": "sentence", "title": title, "clips": [{
        "start": 0, "duration": 4, "text": line, "caption": "操作演示",
        "visual": {"type": "card", "text": "操作演示"},
    }]}
    def paint():
        stage.evaluate("props => show(20, 'sentence', props)", props)
        return stage.locator("[data-video-caption]").text_content().replace("\n", "")

    assert paint() == "操作演示"  # the default template's legacy summary
    props["videoStyle"] = STYLE
    assert paint() == line
    widths = stage.get_by_text(title, exact=True).evaluate("""el => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return [...range.getClientRects()].map(rect => rect.width);
    }""")
    assert len(widths) == 2 and min(widths) >= max(widths) * .6, widths
    props["clips"][0]["caption"] = "手动填写的字幕"
    assert paint() == "手动填写的字幕"
