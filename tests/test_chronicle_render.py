"""Tests for chronicle-frame still compositor and cover-safe crop."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from services.ingestion.chronicle_render import (
    crop_top_cover,
    build_summary_layout,
    hero_inner_box,
    hero_motion_at,
    ken_burns_scale_at,
    paint_summary_chrome,
    pick_card_motion_effect,
    render_chronicle_cover,
    render_chronicle_frame,
    scaled_hero,
    summary_chrome_box,
    _prepare_summary_lines,
    _wrap_line,
)
from services.ingestion.render_templates import get_render_template


GOLD = (232, 197, 71)


def _template():
    return get_render_template("chronicle_archive_tech_blue")


def _evidence_template():
    return get_render_template("chronicle_evidence_stack")


def _red_image(path: Path) -> Path:
    Image.new("RGB", (800, 600), (220, 30, 30)).save(path)
    return path


def test_crop_top_cover_keeps_top_pixels():
    frame = Image.new("RGB", (1080, 1920), (0, 0, 0))
    frame.putpixel((10, 10), (255, 0, 0))
    frame.putpixel((10, 1500), (0, 255, 0))
    cover = crop_top_cover(frame, 1080, 1440)
    assert cover.size == (1080, 1440)
    assert cover.getpixel((10, 10)) == (255, 0, 0)
    with pytest.raises(IndexError):
        cover.getpixel((10, 1500))


def test_chronicle_cover_matches_video_canvas(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas = template.get("canvas") or {}
    result = render_chronicle_cover(
        article_id="art_c",
        draft={
            "main_line1": "突发！测试标题",
            "sub_title": "副标题一行",
            "sub_title2": "钩子第二行",
            "summary": "小牛说：这是摘要",
            "tags": "#人工智能 #大模型",
        },
        image_path=str(img),
        template=template,
        output_dir=tmp_path,
    )
    assert result["success"] is True
    saved = Image.open(tmp_path / Path(result["cover_path"]).name)
    assert saved.size == (int(canvas.get("width") or 1080), int(canvas.get("height") or 1920))
    assert saved.size == (1080, 1920)


def test_chronicle_cover_skips_summary_keeps_chrome(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    result = render_chronicle_cover(
        article_id="art_footer",
        draft={
            "main_line1": "突发！测试标题",
            "sub_title": "副标题一行",
            "sub_title2": "钩子第二行",
            "summary": "小牛说：这是摘要正文",
            "tags": "#大模型",
        },
        image_path=str(img),
        template=_template(),
        output_dir=tmp_path,
    )
    assert result["success"] is True
    saved = Image.open(tmp_path / Path(result["cover_path"]).name)
    assert saved.size == (1080, 1920)
    labels = [text for _, text in drawn]
    footer_left = str((_template().get("chrome") or {}).get("footer_left") or "快讯档案")
    assert footer_left in labels
    assert any("测试标题" in text for text in labels)
    assert not any("这是摘要正文" in text for text in labels)
    footer_y = next(xy[1] for xy, text in drawn if text == footer_left)
    assert footer_y > 1440


def test_chronicle_card_contains_hero_image_not_gold(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    frame = render_chronicle_frame(
        draft={"main_line1": "突发！标题", "tags": "#大模型"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    # Card interior should pick up the red hero crop.
    sample = frame.getpixel((540, 980))
    assert sample[0] > 150
    assert sample[1] < 80
    # No gold accent leftover from the reference poster.
    pixels = list(frame.get_flattened_data()) if hasattr(frame, "get_flattened_data") else list(frame.getdata())
    goldish = sum(1 for r, g, b in pixels if abs(r - GOLD[0]) < 20 and abs(g - GOLD[1]) < 20 and abs(b - GOLD[2]) < 25)
    assert goldish < 50


def test_chronicle_does_not_draw_follow_or_source(tmp_path, monkeypatch):
    drawn: list[str] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append(str(text))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={"main_line1": "突发！标题", "tags": "#人工智能 #Agent"},
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_footer=True,
        source_name="量子位",
    )
    blob = " ".join(drawn)
    assert "Follow" not in blob
    assert "量子位" not in blob
    assert "Agent" not in blob
    assert "AI 资讯" in blob
    assert "EVIDENCE" not in blob


def test_chronicle_omits_card_keyword(tmp_path, monkeypatch):
    drawn: list[str] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append(str(text))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={
            "main_line1": "突发！标题",
            "tags": "#大模型 #Agent",
            "highlight_keywords": ["点火"],
        },
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_footer=False,
    )
    blob = " ".join(drawn)
    assert "大模型" not in blob
    assert "Agent" not in blob
    assert "点火" not in blob
    assert "快讯" not in blob


def test_chronicle_hero_fills_card_without_keyword_gutter(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    card_top = int(canvas_h * float((template.get("layout") or {}).get("card_top_percent", 32)) / 100.0)
    frame = render_chronicle_frame(
        draft={"main_line1": "突发！标题", "tags": "#大模型"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    sample = frame.getpixel((540, card_top + 24))
    assert sample[0] > 150
    assert sample[1] < 80


def test_chronicle_title_highlights_keyword(tmp_path, monkeypatch):
    painted: list[tuple[str, object]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        painted.append((str(text), kwargs.get("fill")))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={
            "main_line1": "突发！DeepSeek发布",
            "highlight_keywords": ["DeepSeek"],
        },
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_footer=False,
    )
    hi = [(text, fill) for text, fill in painted if text == "DeepSeek"]
    assert hi
    assert hi[0][1] != (244, 247, 250)


def test_chronicle_summary_highlights_keyword(tmp_path, monkeypatch):
    painted: list[tuple[object, str, object]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        painted.append((xy, str(text), kwargs.get("fill")))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    render_chronicle_frame(
        draft={
            "main_line1": "突发！标题",
            "summary": "小牛说：DeepSeek发布了新模型",
            "highlight_keywords": ["DeepSeek"],
        },
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
    )
    footer_hits = [
        (xy, text, fill)
        for xy, text, fill in painted
        if text == "DeepSeek" and xy[1] >= int(canvas_h * 0.70)
    ]
    assert footer_hits
    assert footer_hits[0][2] != (244, 247, 250)


def test_chronicle_header_has_extra_top_space(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    render_chronicle_frame(
        draft={"main_line1": "突发！标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    brand_y = next(xy[1] for xy, text in drawn if text == "AI 资讯")
    assert brand_y >= int(canvas_h * 0.08)


def test_chronicle_summary_moved_up_10_percent(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    render_chronicle_frame(
        draft={"main_line1": "突发！标题", "summary": "小牛说：这是摘要正文"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
    )
    summary_y = next(xy[1] for xy, text in drawn if "这是摘要正文" in text)
    summary_pct = float((template.get("typography") or {}).get("summary_y_percent", 75.2)) / 100.0
    assert summary_y == int(canvas_h * summary_pct)
    assert abs(summary_pct - 0.732) < 0.001
    assert int(canvas_h * 0.71) < summary_y < int(canvas_h * 0.76)


def test_chronicle_card_and_summary_shifted_up_from_header_pad(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    card_top_pct = float((template.get("layout") or {}).get("card_top_percent", 32)) / 100.0
    frame = render_chronicle_frame(
        draft={"main_line1": "突发！标题", "summary": "小牛说：这是摘要正文"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
    )
    card_top = int(canvas_h * card_top_pct)
    sample = frame.getpixel((540, card_top + 24))
    assert sample[0] > 150
    assert sample[1] < 80
    summary_y = next(xy[1] for xy, text in drawn if "这是摘要正文" in text)
    assert summary_y < int(canvas_h * 0.78)


def test_chronicle_footer_chrome_sits_below_summary(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    render_chronicle_frame(
        draft={"main_line1": "突发！标题", "summary": "小牛说：这是摘要正文"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
    )
    summary_y = next(xy[1] for xy, text in drawn if "这是摘要正文" in text)
    footer_left = str((template.get("chrome") or {}).get("footer_left") or "快讯档案")
    footer_y = next(xy[1] for xy, text in drawn if text == footer_left)
    footer_pct = float((template.get("typography") or {}).get("footer_y_percent", 85.2)) / 100.0
    assert footer_y == int(canvas_h * (footer_pct + 0.02))
    assert footer_y > summary_y
    assert footer_y > int(canvas_h * 0.84)


def test_chronicle_brand_sub_sits_below_brand(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={"main_line1": "突发！标题"},
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_footer=False,
    )
    brand_y = next(xy[1] for xy, text in drawn if text == "AI 资讯")
    sub_y = next(xy[1] for xy, text in drawn if "粉碎AI信息差" in text)
    assert sub_y >= brand_y + 48


def test_chronicle_footer_omits_year(tmp_path, monkeypatch):
    from datetime import datetime

    drawn: list[str] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append(str(text))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={"main_line1": "突发！标题", "summary": "小牛说：摘要"},
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_footer=True,
    )
    year = str(datetime.now().year)
    assert year not in drawn
    assert any(text.startswith("RECORD") for text in drawn)


def test_chronicle_main_title_has_background_band(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    frame = render_chronicle_frame(
        draft={"main_line1": "小米玄戒O3安兔兔跑分破500万", "main_line2": "网友：522万分？先别吹"},
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_hero=False,
        include_footer=False,
    )
    typo = _template().get("typography") or {}
    bg = tuple(int(typo["title_bg_color"].lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    layout = _template().get("layout") or {}
    title_top = int(1920 * float(layout.get("title_top_percent", 11)) / 100.0)
    sample = frame.getpixel((120, title_top + 20))
    assert sample[2] > sample[0] + 10

    # main_line2 区域不应铺主标题背景色（背景仅包住 main_line1）
    line2_sample = frame.getpixel((120, title_top + 80))
    assert abs(line2_sample[0] - bg[0]) > 20 or abs(line2_sample[1] - bg[1]) > 20


def test_chronicle_backdrop_has_tech_depth(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    frame = render_chronicle_frame(
        draft={"main_line1": "突发！标题"},
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_hero=False,
        include_footer=False,
    )
    crop = frame.crop((720, 220, 960, 400))
    arr = np.array(crop, dtype=np.float32)
    assert float(arr.std()) > 6.0
    cyanish = int(np.sum((arr[:, :, 2] > arr[:, :, 0] + 8) & (arr[:, :, 2] > 28)))
    assert cyanish > 200


def test_ken_burns_scale_eases_from_start_to_end():
    assert ken_burns_scale_at(0, 4, 1.0, 1.15) == 1.0
    assert ken_burns_scale_at(4, 4, 1.0, 1.15) == 1.15
    mid = ken_burns_scale_at(2, 4, 1.0, 1.15)
    assert 1.0 < mid < 1.15


def test_scaled_hero_letterboxes_so_long_edge_stays_visible():
    wide = Image.new("RGB", (200, 80), (0, 0, 180))
    for x in range(24):
        for y in range(80):
            wide.putpixel((x, y), (255, 0, 0))
            wide.putpixel((199 - x, y), (0, 255, 0))
    wide_fitted = scaled_hero(wide, 80, 80, 1.0)
    assert wide_fitted.size == (80, 80)
    left = wide_fitted.getpixel((2, 40))
    right = wide_fitted.getpixel((77, 40))
    bar = wide_fitted.getpixel((40, 2))
    assert left[0] > 180 and left[1] < 40
    assert right[1] > 180 and right[0] < 40
    assert bar[2] < 80

    tall = Image.new("RGB", (80, 200), (0, 0, 180))
    for y in range(24):
        for x in range(80):
            tall.putpixel((x, y), (255, 0, 0))
            tall.putpixel((x, 199 - y), (0, 255, 0))
    tall_fitted = scaled_hero(tall, 80, 80, 1.0)
    assert tall_fitted.size == (80, 80)
    top = tall_fitted.getpixel((40, 2))
    bottom = tall_fitted.getpixel((40, 77))
    side = tall_fitted.getpixel((2, 40))
    assert top[0] > 180 and top[1] < 40
    assert bottom[1] > 180 and bottom[0] < 40
    assert side[2] < 80


def test_scaled_hero_zoom_changes_pixels(tmp_path):
    img = Image.new("RGB", (200, 200), (0, 0, 180))
    img.putpixel((100, 100), (255, 0, 0))
    a = scaled_hero(img, 80, 80, 1.0)
    b = scaled_hero(img, 80, 80, 1.5)
    assert a.size == b.size == (80, 80)
    assert list(a.getdata()) != list(b.getdata())


def test_chronicle_layout_reads_card_and_summary_percents():
    template = _template()
    layout = template.get("layout") or {}
    typo = template.get("typography") or {}
    assert float(layout["card_top_percent"]) == 33.2
    assert float(layout["card_bottom_percent"]) == 72.8
    assert float(typo["summary_y_percent"]) == 73.2
    left, top, right, bottom = hero_inner_box(1080, 1920, template)
    assert top == int(1920 * 0.332)
    assert bottom == int(1920 * 0.728)


def test_hero_motion_entrance_settles_without_crop():
    start = hero_motion_at(0, 4, "zoom_in", end_scale=1.22, pan=0.7)
    mid = hero_motion_at(0.2, 4, "zoom_in", end_scale=1.22, pan=0.7)
    held = hero_motion_at(0.4, 4, "zoom_in", end_scale=1.22, pan=0.7)
    end = hero_motion_at(4, 4, "zoom_in", end_scale=1.22, pan=0.7)
    assert start[0] < 1.0
    assert start[1] == start[2] == 0.0
    assert start[0] < mid[0] <= 1.0
    assert held == (1.0, 0.0, 0.0)
    assert end == (1.0, 0.0, 0.0)


def test_hero_motion_pan_rests_at_full_frame():
    end = hero_motion_at(2, 2, "pan_left", end_scale=1.22, pan=0.7)
    assert end == (1.0, 0.0, 0.0)


def test_pick_card_motion_effect_is_stable_and_varies_by_index():
    effects = ["zoom_in", "pan_left", "zoom_out", "pan_up"]
    a = pick_card_motion_effect(effects, seed="art1", index=0)
    b = pick_card_motion_effect(effects, seed="art1", index=0)
    c = pick_card_motion_effect(effects, seed="art1", index=1)
    assert a == b
    assert a in effects
    assert c in effects


def test_scaled_hero_pan_offset_changes_crop():
    img = Image.new("RGB", (200, 200), (0, 0, 180))
    img.putpixel((40, 100), (255, 0, 0))
    img.putpixel((160, 100), (0, 255, 0))
    left = scaled_hero(img, 80, 80, 1.5, offset_x=-1.0)
    right = scaled_hero(img, 80, 80, 1.5, offset_x=1.0)
    assert list(left.getdata()) != list(right.getdata())


def test_archive_title_stays_above_card(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    card_top = int(canvas_h * float((template.get("layout") or {}).get("card_top_percent", 35)) / 100.0)
    render_chronicle_frame(
        draft={"main_line1": "突发！档案标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    title_y = next(xy[1] for xy, text in drawn if "档案标题" in text)
    assert title_y < card_top


def test_evidence_title_sits_below_card(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _evidence_template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    card_bottom = int(
        canvas_h * float((template.get("layout") or {}).get("card_bottom_percent", 52)) / 100.0
    )
    title_top = int(
        canvas_h * float((template.get("layout") or {}).get("title_top_percent", 55)) / 100.0
    )
    render_chronicle_frame(
        draft={"main_line1": "突发！证据标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    title_y = next(xy[1] for xy, text in drawn if "证据标题" in text)
    assert title_y >= card_bottom
    assert title_y == title_top


def test_unknown_title_placement_keeps_archive_order(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    template.setdefault("layout", {})["title_placement"] = "sideways"
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    card_top = int(canvas_h * float(template["layout"].get("card_top_percent", 35)) / 100.0)
    render_chronicle_frame(
        draft={"main_line1": "突发！未知排版"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    title_y = next(xy[1] for xy, text in drawn if "未知排版" in text)
    assert title_y < card_top


def test_evidence_title_rule_uses_accent(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    template = _evidence_template()
    canvas_w = int((template.get("canvas") or {}).get("width") or 1080)
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    title_top = int(canvas_h * float(template["layout"]["title_top_percent"]) / 100.0)
    rule_x = int(canvas_w * 0.045)
    frame = render_chronicle_frame(
        draft={"main_line1": "突发！证据标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    sample = frame.getpixel((rule_x + 1, title_top + 5))
    assert sample[2] > sample[0] + 40
    assert sample[1] > 150


def test_evidence_summary_uses_summary_color(tmp_path, monkeypatch):
    painted: list[tuple[object, str, object]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        painted.append((xy, str(text), kwargs.get("fill")))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _evidence_template()
    render_chronicle_frame(
        draft={
            "main_line1": "突发！证据标题",
            "summary": "小牛说：这是评论腔摘要",
        },
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
    )
    hits = [(text, fill) for _xy, text, fill in painted if "这是评论腔摘要" in text]
    assert hits
    assert hits[0][1] == (158, 201, 216)


def test_archive_summary_stays_white_without_summary_color(tmp_path, monkeypatch):
    painted: list[tuple[str, object]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        painted.append((str(text), kwargs.get("fill")))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={"main_line1": "突发！档案标题", "summary": "小牛说：这是摘要正文"},
        image=Image.open(img).convert("RGB"),
        template=_template(),
        include_footer=True,
    )
    hits = [(text, fill) for text, fill in painted if "这是摘要正文" in text]
    assert hits
    assert hits[0][1] == (244, 247, 250)


def test_evidence_cover_skips_summary_keeps_title(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _evidence_template()
    result = render_chronicle_cover(
        article_id="art_evidence_cover",
        draft={
            "main_line1": "突发！证据封面标题",
            "summary": "小牛说：这是不应出现的摘要",
        },
        image_path=str(img),
        template=template,
        output_dir=tmp_path,
    )
    assert result["success"] is True
    labels = [text for _, text in drawn]
    assert any("证据封面标题" in text for text in labels)
    assert not any("这是不应出现的摘要" in text for text in labels)
    assert "AI 资讯" in labels
    assert not any(text == "AI 快讯" for text in labels)


def test_evidence_brand_and_record_sit_in_footer(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _evidence_template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    render_chronicle_frame(
        draft={"main_line1": "突发！证据标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
        include_summary=False,
    )
    brand_y = next(xy[1] for xy, text in drawn if text == "AI 资讯")
    record_y = next(xy[1] for xy, text in drawn if str(text).startswith("RECORD"))
    assert brand_y >= int(canvas_h * 0.80)
    assert record_y >= int(canvas_h * 0.80)


def test_evidence_omits_flash_news_and_brand_sub(tmp_path, monkeypatch):
    drawn: list[str] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append(str(text))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    render_chronicle_frame(
        draft={"main_line1": "突发！证据标题", "summary": "小牛说：摘要"},
        image=Image.open(img).convert("RGB"),
        template=_evidence_template(),
        include_footer=True,
    )
    assert "AI 快讯" not in drawn
    assert not any("粉碎AI信息差" in text for text in drawn)


def test_evidence_card_fills_top_space(tmp_path):
    img = _red_image(tmp_path / "shot.jpg")
    template = _evidence_template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    card_top_pct = float((template.get("layout") or {}).get("card_top_percent", 18))
    assert card_top_pct <= 6
    frame = render_chronicle_frame(
        draft={"main_line1": "突发！证据标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    left, top, right, bottom = hero_inner_box(1080, canvas_h, template)
    sample = frame.getpixel(((left + right) // 2, (top + bottom) // 2))
    assert sample[0] > 150
    assert sample[1] < 80


def test_archive_brand_stays_in_header(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    canvas_h = int((template.get("canvas") or {}).get("height") or 1920)
    render_chronicle_frame(
        draft={"main_line1": "突发！档案标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=True,
    )
    brand_y = next(xy[1] for xy, text in drawn if text == "AI 资讯")
    assert brand_y < int(canvas_h * 0.20)
    assert any(text == "AI 快讯" for _, text in drawn)


def _two_frame_gif(path: Path, *, duration_ms: int = 100) -> Path:
    red = Image.new("RGB", (120, 120), (220, 20, 20))
    blue = Image.new("RGB", (120, 120), (20, 40, 220))
    red.save(
        path,
        save_all=True,
        append_images=[blue],
        duration=duration_ms,
        loop=0,
        format="GIF",
    )
    return path


def test_chronicle_hero_at_gif_skips_ken_burns(tmp_path):
    from services.ingestion.chronicle_render import chronicle_hero_at
    from services.ingestion.hero_animation import load_hero_animation

    anim = load_hero_animation(_two_frame_gif(tmp_path / "loop.gif"))
    first, scale_a, ox_a, oy_a = chronicle_hero_at(
        anim, 0.0, duration=4.0, effect="zoom_in", end_scale=1.22, pan=0.7
    )
    second, scale_b, ox_b, oy_b = chronicle_hero_at(
        anim, 0.12, duration=4.0, effect="zoom_in", end_scale=1.22, pan=0.7
    )
    assert scale_a == scale_b == 1.0
    assert (ox_a, oy_a) == (ox_b, oy_b) == (0.0, 0.0)
    assert first.getpixel((8, 8)) != second.getpixel((8, 8))


def test_chronicle_hero_at_still_rests_after_entrance(tmp_path):
    from services.ingestion.chronicle_render import chronicle_hero_at
    from services.ingestion.hero_animation import load_hero_animation

    path = tmp_path / "still.jpg"
    Image.new("RGB", (64, 64), (10, 180, 10)).save(path)
    anim = load_hero_animation(path)
    _, scale_start, _, _ = chronicle_hero_at(
        anim, 0.0, duration=4.0, effect="zoom_in", end_scale=1.22, pan=0.7
    )
    _, scale_end, _, _ = chronicle_hero_at(
        anim, 4.0, duration=4.0, effect="zoom_in", end_scale=1.22, pan=0.7
    )
    assert scale_start < 1.0
    assert scale_end == 1.0


def test_summary_bottom_pad_and_title_line_gap_follow_template():
    from PIL import ImageDraw

    from services.ingestion.chronicle_render import _draw_title_block, _truetype

    template = _template()
    layout = build_summary_layout(
        draft={"summary": "第一行摘要足够长。第二行继续写完整。"},
        template=template,
        width=1080,
        height=1920,
    )
    assert layout.pad_bottom == 31
    _, _, _, bottom = summary_chrome_box(layout)
    line_count = max(1, len(layout.lines))
    text_h = line_count * layout.font_size + max(0, line_count - 1) * layout.line_gap
    assert bottom - (layout.summary_y + text_h) == 31

    tighter = dict(template)
    tighter["typography"] = dict(template["typography"])
    tighter["typography"]["summary_pad_bottom_px"] = 12
    tight = build_summary_layout(
        draft={"summary": "第一行摘要足够长。第二行继续写完整。"},
        template=tighter,
        width=1080,
        height=1920,
    )
    assert tight.pad_bottom == 12

    image = Image.new("RGB", (900, 700), (0, 0, 0))
    draw = ImageDraw.Draw(image)
    title_font = _truetype(40, bold=True)
    subtitle_font = _truetype(32)
    draft = {
        "main_line1": "主标题甲",
        "main_line2": "主标题乙",
        "sub_title": "副标题",
        "sub_title2": "钩子",
    }
    common = dict(
        draft=draft,
        title_x=40,
        title_top=40,
        title_max_w=800,
        title_font=title_font,
        subtitle_font=subtitle_font,
        sub_size=32,
        text_color=(255, 255, 255),
        title_hi=(255, 236, 48),
        hook_color=(61, 220, 255),
        title_keywords=[],
    )
    y_tight = _draw_title_block(draw, title_line_gap=8, **common)
    y_loose = _draw_title_block(draw, title_line_gap=14, **common)
    assert y_loose - y_tight == 24


def test_summary_chrome_has_border_and_moving_bottom_glow():
    template = _template()
    layout = build_summary_layout(
        draft={"summary": "小牛说：这是一段足够长的摘要，用来撑开底部光带。"},
        template=template,
        width=1080,
        height=1920,
    )
    base = Image.new("RGB", (1080, 1920), (7, 11, 16))
    early = paint_summary_chrome(base, layout, 0.0)
    later = paint_summary_chrome(base, layout, 1.4)
    left, top, right, bottom = summary_chrome_box(layout)
    edge_samples = [early.getpixel((left + 1, y)) for y in range(top + 8, bottom - 8, 6)]
    assert any(pixel[1] > 80 and pixel[2] > 120 for pixel in edge_samples)
    interior_y = top + max(12, (bottom - top) // 3)
    interior_early = [early.getpixel((x, interior_y)) for x in range(left + 30, right - 30, 10)]
    interior_later = [later.getpixel((x, interior_y)) for x in range(left + 30, right - 30, 10)]
    assert interior_early != interior_later
    assert all(max(pixel) < 90 for pixel in interior_early)


def test_chronicle_live_frame_gif_card_changes_color(tmp_path):
    from services.ingestion.chronicle_render import (
        compose_chronicle_live_frame,
        hero_inner_box,
        render_chronicle_frame,
    )
    from services.ingestion.hero_animation import load_hero_animation

    gif = _two_frame_gif(tmp_path / "loop.gif")
    template = _template()
    anim = load_hero_animation(gif)
    chrome = render_chronicle_frame(
        draft={"main_line1": "动图标题"},
        image=anim.frames[0],
        template=template,
        include_footer=True,
        include_hero=False,
    )
    inner = hero_inner_box(1080, 1920, template)
    cx = (inner[0] + inner[2]) // 2
    cy = (inner[1] + inner[3]) // 2
    f0 = compose_chronicle_live_frame(
        chrome=chrome,
        anim=anim,
        t=0.0,
        inner=inner,
        duration=1.0,
        effect="zoom_in",
        end_scale=1.22,
        pan=0.7,
        apply_motion=False,
    )
    f1 = compose_chronicle_live_frame(
        chrome=chrome,
        anim=anim,
        t=0.08,
        inner=inner,
        duration=1.0,
        effect="zoom_in",
        end_scale=1.22,
        pan=0.7,
        apply_motion=False,
    )
    r0, _, b0 = f0.getpixel((cx, cy))
    r1, _, b1 = f1.getpixel((cx, cy))
    assert r0 > b0
    assert b1 > r1


def test_wrap_line_allows_more_than_three_lines():
    from PIL import Image, ImageDraw

    from services.ingestion.chronicle_render import _truetype

    draw = ImageDraw.Draw(Image.new("RGB", (1080, 200)))
    font = _truetype(34)
    text = "这是一段较长的摘要内容，用于验证换行不会被三行上限截断。" * 3
    lines = _wrap_line(text, font, 900, draw)
    assert len(lines) > 3


def test_prepare_summary_lines_uses_summary_font_id(monkeypatch):
    from PIL import Image, ImageDraw

    from services.ingestion.chronicle_render import _prepare_summary_lines

    seen: list[str | None] = []

    def _fake_load_fonts(*_args, **_kwargs):
        seen.append(_kwargs.get("summary_font_id"))
        from utils.video_utils import _load_fonts as real

        return real(*_args, **_kwargs)

    monkeypatch.setattr("services.ingestion.chronicle_render._load_fonts", _fake_load_fonts)
    draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
    _prepare_summary_lines(
        draw,
        "测试摘要字体",
        max_width=900,
        summary_y=1300,
        footer_y=1750,
        preferred_font_size=34,
        summary_font_id="jinling_sc",
    )
    assert seen and seen[0] == "jinling_sc"


def test_prepare_summary_lines_uses_layout_budget_not_three_line_cap():
    from PIL import Image, ImageDraw

    from services.ingestion.chronicle_render import _prepare_summary_lines, _truetype

    draw = ImageDraw.Draw(Image.new("RGB", (1080, 1920)))
    summary = "小牛说：" + "人工智能行业持续演进，值得持续关注最新动态。" * 6
    font = _truetype(34)
    wrapped = _wrap_line(summary, font, 900, draw)
    assert len(wrapped) > 3
    _font, lines, _size = _prepare_summary_lines(
        draw,
        summary,
        max_width=900,
        summary_y=1300,
        footer_y=1750,
        preferred_font_size=34,
    )
    assert len(lines) == len(wrapped)
    assert len(lines) > 3


def test_chronicle_title_x_percent_moves_main_line(tmp_path, monkeypatch):
    drawn: list[tuple[object, str]] = []
    from PIL import ImageDraw

    original = ImageDraw.ImageDraw.text

    def spy(self, xy, text, **kwargs):
        drawn.append((xy, str(text)))
        return original(self, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    img = _red_image(tmp_path / "shot.jpg")
    template = _template()
    template.setdefault("typography", {})["title_x_percent"] = 20
    render_chronicle_frame(
        draft={"main_line1": "宽度参数化标题"},
        image=Image.open(img).convert("RGB"),
        template=template,
        include_footer=False,
    )
    title_x = next(xy[0] for xy, text in drawn if "宽度参数化标题" in text)
    assert title_x == int(1080 * 0.20)
