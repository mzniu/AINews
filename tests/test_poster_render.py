"""poster_news PIL rendering."""
from __future__ import annotations

import pytest
from PIL import Image

from services.ingestion.poster_render import (
    NUMBER_RUN,
    cover_line_font,
    cover_line_runs,
    poster_palette,
    render_poster_cover,
    render_poster_cover_image,
    text_width,
)
from services.ingestion.render_templates import get_render_template

POSTER_COPY = {
    "cover_lines": [
        {"text": "国产AI扔出重磅炸弹！", "role": "hook"},
        {"text": "MiniMax祭出", "role": "subject"},
        {"text": "2.74万亿参数开源巨兽M4！", "role": "number"},
        {"text": "多项评测登顶开源第一！", "role": "result"},
    ],
    "cover_emphasis": "M4！",
    "title_lines": ["国产AI扔出重磅炸弹！", "MiniMax祭出2.74万亿参数开源巨兽M4！", "多项评测登顶开源第一", "国产算力再破天花板"],
    "body_lines": ["国产AI再迎重大突破！", "拥有2.74万亿总参数、660亿激活参数", "更重磅的是", "M4已适配华为昇腾950DT"],
    "source_label": "OFFICIAL · MiniMax",
}
DRAFT = {"main_line1": "MiniMax 发布 M4", "summary": "小牛说：总参数 2.74 万亿。", "poster_copy": POSTER_COPY}


@pytest.fixture
def template():
    return get_render_template("tech_news_poster")


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    from src.utils.paths import get_data_dir

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    get_data_dir.cache_clear()
    yield tmp_path / "data"
    get_data_dir.cache_clear()


@pytest.fixture
def hero(tmp_path):
    path = tmp_path / "hero.png"
    Image.new("RGB", (960, 540), (200, 60, 160)).save(path)
    return path


def test_palette_merges_template_over_defaults():
    palette = poster_palette({"palette": {"ice": "#000000"}})
    assert palette["ice"] == (0, 0, 0)
    assert palette["gold_a"] == (255, 222, 128)


def test_number_regex_skips_model_names():
    assert [m.group(0) for m in NUMBER_RUN.finditer("2.74万亿参数，M4，950DT，660亿，20多家")] == [
        "2.74万亿",
        "660亿",
        "20",
    ]


def test_cover_number_line_colors_digits_and_emphasis(template):
    palette = poster_palette(template)
    runs = cover_line_runs("2.74万亿参数开源巨兽M4！", "number", "M4！", palette)
    assert runs[0] == ("2.74万亿", palette["gold_a"])
    assert runs[1] == ("参数开源巨兽", palette["text"])
    assert runs[2] == ("M4！", ("grad", palette["ice"], palette["violet"]))


def test_cover_result_line_emphasis_is_gold(template):
    palette = poster_palette(template)
    runs = cover_line_runs("多项评测登顶开源第一！", "result", "开源第一！", palette)
    assert runs == [("多项评测登顶", palette["text"]), ("开源第一！", palette["gold_a"])]


def test_cover_subject_line_uses_dark_text(template):
    palette = poster_palette(template)
    assert cover_line_runs("MiniMax祭出", "subject", "", palette) == [("MiniMax祭出", (14, 16, 26))]


@pytest.mark.parametrize("role", ["hook", "number", "result"])
def test_long_cover_line_font_fits_content_width(template, role):
    text = "国产大模型公司今日正式发布全新一代开源旗舰"
    font, limit = cover_line_font(template["typography"]["cover_font_id"], text, role, 1080)
    assert limit <= int(1080 * 0.88)
    assert text_width(font, text) <= limit


def test_short_cover_line_keeps_upper_size(template):
    font, _ = cover_line_font(template["typography"]["cover_font_id"], "MiniMax祭出", "subject", 1080)
    assert font.size == 112


def test_cover_image_is_canvas_sized(template, hero):
    with Image.open(hero) as src:
        cover = render_poster_cover_image(DRAFT, src, template, date_text="2026.12.08")
    assert cover.size == (1080, 1920)
    assert cover.mode == "RGB"


def test_cover_without_poster_copy_uses_fallback(template, hero):
    draft = {"main_line1": "MiniMax 发布 M4", "main_line2": "参数2.74万亿", "summary": "小牛说：测试。"}
    with Image.open(hero) as src:
        assert render_poster_cover_image(draft, src, template).size == (1080, 1920)


def test_render_poster_cover_writes_jpeg(template, hero, data_dir):
    result = render_poster_cover(article_id="art1", draft=DRAFT, image_path=str(hero), template=template)
    assert result["success"] is True
    assert result["layout_kind"] == "poster_news"
    written = data_dir / "publish" / "covers" / "art1_cover.jpg"
    with Image.open(written) as img:
        assert img.size == (1080, 1920)


def test_render_poster_cover_missing_source(template, data_dir):
    result = render_poster_cover(article_id="a", draft=DRAFT, image_path="nope.png", template=template)
    assert result["success"] is False
    assert result["error"].startswith("cover_source_missing")


def test_cover_dispatch_routes_poster_news(template, hero, data_dir):
    from services.ingestion.cover_render_service import render_article_cover

    result = render_article_cover(article_id="art2", draft=DRAFT, image_path=str(hero), template=template)
    assert result["success"] is True
    assert result["layout_kind"] == "poster_news"


from services.ingestion.poster_render import (
    _script_runs,
    body_line_runs,
    build_poster_video_props,
    order_poster_clips,
    poster_clip_enter_progress,
    poster_label_fonts,
    render_poster_body_frame,
    render_poster_video,
    text_width_mixed,
    title_line_specs,
    video_title_line_specs,
)
from services.ingestion.poster_copy import resolve_poster_copy


def test_legacy_video_title_specs_match_cover_styling(template):
    template = {**template, "copy_strategy": "editorial-v1", "layout": {"card_top_percent": 33}}
    specs = video_title_line_specs(resolve_poster_copy(DRAFT), template)
    assert len(specs) == 4
    assert specs[0]["role"] == "hook" and specs[0].get("shadow")
    assert specs[1]["bar"] == "gold" and any(run["tone"] == "dark" for run in specs[1]["runs"])
    assert specs[2]["role"] == "number" and specs[2].get("emphasisUnderline")
    assert specs[2]["fontSize"] > 50
    assert specs[3]["bar"] == "blue"


def test_title_specs_color_first_lines_gold(template):
    four = title_line_specs(resolve_poster_copy(DRAFT), template)
    assert [spec["tone"] for spec in four] == ["gold", "gold", "plain", "plain"]
    assert all(40 <= spec["fontSize"] <= template["typography"]["title_font_size"] for spec in four)
    three = dict(POSTER_COPY, title_lines=POSTER_COPY["title_lines"][:3])
    tones = [spec["tone"] for spec in title_line_specs(resolve_poster_copy({"poster_copy": three}), template)]
    assert tones == ["gold", "plain", "plain"]


def test_clip_enter_progress_eases_in():
    assert poster_clip_enter_progress(0.0, 30) == 0.0
    mid = poster_clip_enter_progress(0.23, 30)
    assert 0.0 < mid < 1.0
    assert poster_clip_enter_progress(1.0, 30) == 1.0


def test_script_runs_split_latin_and_cjk():
    assert _script_runs("SOURCE · 36氪") == [("SOURCE · 36", False), ("氪", True)]


def test_mixed_label_width_uses_cjk_face(template):
    latin, cjk = poster_label_fonts(template["typography"], 20)
    label = "SOURCE · 财联社"
    assert text_width_mixed(label, latin, cjk) >= text_width(cjk, "财联社")


def test_body_runs_mark_numbers_and_turn_lines():
    assert body_line_runs("更重磅的是") == [{"text": "更重磅的是", "tone": "turn"}]
    assert body_line_runs("拥有2.74万亿总参数") == [
        {"text": "拥有", "tone": "plain"},
        {"text": "2.74万亿", "tone": "number"},
        {"text": "总参数", "tone": "plain"},
    ]


def test_order_puts_videos_last():
    paths, durations = order_poster_clips(["a.mp4", "b.png", "c.jpg", "d.webm"], [1.0, 2.0, 3.0, 4.0])
    assert paths == ["b.png", "c.jpg", "a.mp4", "d.webm"]
    assert durations == [2.0, 3.0, 1.0, 4.0]


def test_body_frame_is_canvas_sized(template, hero):
    with Image.open(hero) as src:
        frame = render_poster_body_frame(DRAFT, src, template, date_text="2026.12.08")
    assert frame.size == (1080, 1920)


def test_portrait_background_motion_is_repeatable_and_keeps_media_static(template, hero):
    from PIL import ImageChops
    from services.ingestion.poster_render import _window_box

    with Image.open(hero) as image:
        early = render_poster_body_frame(DRAFT, image, template, time_sec=0)
        later = render_poster_body_frame(DRAFT, image, template, time_sec=3)
        repeat = render_poster_body_frame(DRAFT, image, template, time_sec=0)

    assert ImageChops.difference(early, repeat).getbbox() is None
    assert ImageChops.difference(early, later).getbbox()
    x0, y0, x1, y1 = _window_box(template)
    assert ImageChops.difference(early.crop((x0 + 40, y0 + 40, x1 - 40, y1 - 40)), later.crop((x0 + 40, y0 + 40, x1 - 40, y1 - 40))).getbbox() is None
    cycle = template["video"]["background_motion"]["cycle_sec"]
    with Image.open(hero) as image:
        at_cycle = render_poster_body_frame(DRAFT, image, template, time_sec=cycle)
    assert ImageChops.difference(early, at_cycle).getbbox() is None


def test_portrait_background_motion_can_be_disabled(template, hero):
    from PIL import ImageChops

    static = {**template, "video": {**template["video"], "background_motion": {"enabled": False}}}
    with Image.open(hero) as image:
        first = render_poster_body_frame(DRAFT, image, static, time_sec=0)
        later = render_poster_body_frame(DRAFT, image, static, time_sec=5)
    assert ImageChops.difference(first, later).getbbox() is None


def test_long_image_scrolls(template, tmp_path):
    tall = Image.new("RGB", (600, 2400), (0, 0, 0))
    tall.paste((255, 0, 0), (0, 0, 600, 300))
    tall.paste((0, 0, 255), (0, 2100, 600, 2400))
    top = render_poster_body_frame(DRAFT, tall, template, scroll=0.0)
    bottom = render_poster_body_frame(DRAFT, tall, template, scroll=1.0)
    probe = (540, int(top.height * template["layout"]["card_top_percent"] / 100) + 60)
    assert top.getpixel(probe)[0] > 200
    assert bottom.getpixel(probe)[0] < 50


def test_build_props_shapes(template, hero):
    props = build_poster_video_props(
        article_id="a1",
        draft=DRAFT,
        image_paths=["clip.mp4", str(hero)],
        durations=[2.0, 3.0],
        bgm_path="static/music/x.mp3",
        template=template,
        stage=lambda path, index: f"staged/{index}",
        date_text="2026.12.08",
    )
    assert [img["isVideo"] for img in props["images"]] == [False, True]
    assert {k: v for k, v in props["images"][0].items() if k != "caption"} == {
        "path": "staged/0",
        "duration": 3.0,
        "aspect": 0.5625,
        "isVideo": False,
        "isGif": False,
    }
    assert props["audioPath"] == "staged/2"
    assert [line["text"] for line in props["titleLines"]] == POSTER_COPY["title_lines"]
    first = props["images"][0]["caption"]
    assert first == props["images"][1]["caption"]
    assert "".join(row[0]["text"] for row in first["lines"]) == "".join(POSTER_COPY["body_lines"])
    assert props["bodyLines"][2] == [{"text": "更重磅的是", "tone": "turn"}]
    assert "sourceLabel" not in props and "dateText" not in props
    assert props["longImageRatio"] == 1.6
    assert props["template"]["layout_kind"] == "poster_news"


def test_build_props_marks_gif(template, tmp_path):
    gif_path = tmp_path / "hero.gif"
    Image.new("RGB", (320, 240), (10, 20, 30)).save(gif_path)
    props = build_poster_video_props(
        article_id="g1",
        draft=DRAFT,
        image_paths=[str(gif_path)],
        durations=[2.0],
        bgm_path="",
        template=template,
        stage=lambda path, index: path,
    )
    assert props["images"][0]["isGif"] is True


def test_poster_limits_loud_news_music_using_only_the_selected_excerpt(template, hero, monkeypatch):
    from services.ingestion import poster_render
    from services.ingestion.cover_video_utils import BGM_VOLUME

    def props(energy):
        return build_poster_video_props(
            article_id="music-gain", draft=DRAFT, image_paths=[str(hero)], durations=[8.5],
            bgm_path="static/music/REVENGE.mp3",
            template={**template, "video": {**template["video"], "news_energy": energy}},
            stage=lambda path, index: f"staged/{index}",
        )

    calls = []

    def measure(path, *, duration):
        calls.append((str(path), duration))
        return -6.0

    monkeypatch.setattr(poster_render, "measure_loudness", measure)
    assert props("high")["bgmVolume"] == pytest.approx(10 ** ((-15 + 6) / 20))
    assert props("balanced")["bgmVolume"] == BGM_VOLUME
    assert len(calls) == 1 and calls[0][0].endswith("REVENGE.mp3") and calls[0][1] == 8.5
    monkeypatch.setattr(poster_render, "measure_loudness", lambda *args, **kwargs: -20)
    assert props("high")["bgmVolume"] == BGM_VOLUME

    def unavailable(*args, **kwargs):
        raise OSError("missing audio tool")

    monkeypatch.setattr(poster_render, "measure_loudness", unavailable)
    assert props("high")["bgmVolume"] == BGM_VOLUME


def test_python_poster_uses_the_same_gain_as_remotion(template, hero, data_dir, monkeypatch):
    from moviepy import AudioFileClip, VideoClip
    from services.ingestion import poster_render
    from src.utils.paths import resolve_local_asset_path

    track = "static/music/REVENGE.mp3"
    monkeypatch.setattr(poster_render, "measure_loudness", lambda *args, **kwargs: -6.0)
    recorded = []

    def capture(clip, *args, **kwargs):
        recorded.append(clip.audio.get_frame(0.4))

    monkeypatch.setattr(VideoClip, "write_videofile", capture)
    spec = {**template, "video": {**template["video"], "news_energy": "high"}}
    result = render_poster_video(
        article_id="news-gain", draft=DRAFT, image_paths=[str(hero)], bgm_path=track,
        template=spec, durations=[1.0],
    )
    assert result["success"]
    with AudioFileClip(str(resolve_local_asset_path(track))) as audio:
        expected = audio.get_frame(0.4) * 10 ** ((-15 + 6) / 20)
        assert recorded[0] == pytest.approx(expected)


def test_python_fallback_gif_uses_videoclip(template, tmp_path, data_dir, monkeypatch):
    from moviepy import VideoClip

    gif_path = tmp_path / "anim.gif"
    f1 = Image.new("RGB", (400, 400), (255, 0, 0))
    f2 = Image.new("RGB", (400, 400), (0, 255, 0))
    f1.save(gif_path, save_all=True, append_images=[f2], duration=120, loop=0)

    collected: list = []

    def fake_concat(clips, **kwargs):
        collected.extend(clips)
        return clips[0]

    def noop_write(self, *args, **kwargs):
        pass

    import moviepy

    monkeypatch.setattr(moviepy, "concatenate_videoclips", fake_concat)
    monkeypatch.setattr(VideoClip, "write_videofile", noop_write)

    result = render_poster_video(
        article_id="gif_vid",
        draft=DRAFT,
        image_paths=[str(gif_path)],
        bgm_path="",
        template={**template, 'video': {**template['video'], 'background_motion': {'enabled': False}}},
        durations=[1.0],
    )
    assert result["success"] is True
    assert len(collected) == 1
    assert type(collected[0]) is VideoClip


def test_python_motion_frames_continue_across_image_cuts(template, tmp_path, data_dir, monkeypatch):
    import numpy as np
    from moviepy import VideoClip

    # Inspect the actual video timeline, including the overlap after a cut.
    frames = {}
    def capture(video, *args, **kwargs):
        for i in (0, 20, 36, 44, 45, 48, 54, 75):
            frames[i] = video.get_frame(i / 30).copy()

    monkeypatch.setattr(VideoClip, "write_videofile", capture)
    spec = {**template, "canvas": {"width": 540, "height": 960, "fps": 30}}
    paths = []
    for index, color in enumerate(("red", "blue")):
        path = tmp_path / f"shot-{index}.png"
        image = Image.new("RGB", (640, 360), color)
        image.paste("white", (85, 0, 110, 360))
        image.save(path)
        paths.append(str(path))
    result = render_poster_video(
        article_id="motion", draft=DRAFT, image_paths=paths, bgm_path="", template=spec, durations=[1.5, 1.5],
    )
    assert result["success"] and result["duration"] == 3.0
    # No jumps in the global wave phase when a new image begins.
    def change(i, j, band):
        return np.abs(frames[i][band].astype(float) - frames[j][band]).mean()
    assert 0 < change(44, 45, slice(865, 960)) < change(0, 44, slice(865, 960))
    assert change(0, 36, slice(60, 196)) > 0
    assert change(36, 75, slice(60, 196)) == 0
    assert change(0, 75, slice(620, 840)) == 0
    assert change(20, 44, slice(330, 440)) > 0
    assert frames[44][390, 270, 0] > 240
    assert 90 < frames[48][390, 270, 0] < 170
    assert frames[54][390, 270, 2] > 240


def test_python_fallback_writes_video(template, hero, data_dir):
    result = render_poster_video(
        article_id="vid1",
        draft=DRAFT,
        image_paths=[str(hero), str(hero)],
        bgm_path="",
        template=template,
        durations=[0.5, 0.5],
    )
    assert result["success"] is True
    assert result["background_motion_applied"] is True
    assert result["video_path"].endswith("vid1_poster.mp4")
    assert (data_dir / "videos" / "vid1_poster.mp4").is_file()


def test_python_poster_video_mixes_bgm_and_fades_the_last_300ms(template, hero, tmp_path, data_dir):
    import subprocess
    import wave

    import numpy as np
    from imageio_ffmpeg import get_ffmpeg_exe

    from src.utils.paths import resolve_local_asset_path

    sample_rate = 22050
    bed = tmp_path / "steady-bed.wav"
    mono = (0.24 * 32767 * np.sin(2 * np.pi * 440 * np.arange(3 * sample_rate) / sample_rate)).astype("<i2")
    with wave.open(str(bed), "wb") as audio:
        audio.setparams((2, 2, sample_rate, 0, "NONE", "not compressed"))
        audio.writeframes(np.repeat(mono[:, None], 2, axis=1).tobytes())

    result = render_poster_video(
        article_id="music_fade",
        draft=DRAFT,
        image_paths=[str(hero)],
        bgm_path=str(bed),
        template=template,
        durations=[2.0],
    )
    assert result["success"] is True
    rendered = resolve_local_asset_path(result["video_path"])
    assert rendered is not None
    decoded = subprocess.check_output(
        [
            get_ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(rendered),
            "-f",
            "f32le",
            "-ac",
            "2",
            "-ar",
            str(sample_rate),
            "pipe:1",
        ]
    )
    samples = np.frombuffer(decoded, dtype="<f4").reshape(-1, 2)

    def rms(start, end):
        window = samples[round(start * sample_rate):round(end * sample_rate)]
        return float(np.sqrt(np.mean(np.square(window))))

    start = rms(0.5, 0.7)
    assert start > 0.08
    assert rms(1.6, 1.69) == pytest.approx(start, rel=0.08)
    assert rms(1.83, 1.87) == pytest.approx(0.5 * start, rel=0.14)
    assert rms(1.95, 1.99) < start * 0.25


@pytest.mark.parametrize("motion", [{"enabled": False}, {"strength": 0}])
def test_static_python_shots_hold_from_frame_zero(template, hero, data_dir, monkeypatch, motion):
    import numpy as np
    from moviepy import VideoClip

    frames = []

    def collect(clip, *args, **kwargs):
        frames.extend(clip.get_frame(t) for t in (0, 0.16, 0.9))

    monkeypatch.setattr(VideoClip, "write_videofile", collect)
    result = render_poster_video(
        article_id="static", draft=DRAFT, image_paths=[str(hero)], bgm_path="",
        template={**template, "video": {**template["video"], "background_motion": motion}}, durations=[1.0],
    )
    assert result["success"] and not result["background_motion_applied"]
    assert len(frames) == 3 and all(np.array_equal(frames[0], frame) for frame in frames[1:])


def test_python_fallback_failure_closes_clips(template, hero, data_dir, monkeypatch):
    from moviepy import ImageClip, VideoClip

    closed = []

    def spy(cls):
        original = cls.close

        def close(self):
            closed.append(self)
            return original(self)

        monkeypatch.setattr(cls, "close", close)

    def boom(self, *args, **kwargs):
        raise RuntimeError("encoder exploded")

    spy(VideoClip)
    spy(ImageClip)
    monkeypatch.setattr(VideoClip, "write_videofile", boom)
    gif = hero.with_suffix(".gif")
    Image.new("RGB", (64, 64), "red").save(
        gif, save_all=True, append_images=[Image.new("RGB", (64, 64), "green")], duration=100, loop=0,
    )
    result = render_poster_video(
        article_id="vid2",
        draft=DRAFT,
        image_paths=[str(hero), str(gif)],
        bgm_path="",
        template={**template, 'video': {**template['video'], 'background_motion': {'enabled': False}}},
        durations=[0.5, 0.5],
    )
    assert result == {"success": False, "error": "encoder exploded"}
    assert any(type(clip) is VideoClip for clip in closed)
    assert any(type(clip) is ImageClip for clip in closed)


def test_video_dispatch_routes_poster_news(template, hero, data_dir, monkeypatch):
    from services.ingestion import video_render_service

    captured = {}

    def fake(**kwargs):
        captured.update(kwargs)
        return {"success": True, "video_path": "/data/videos/x_poster.mp4", "duration": 8.0}

    monkeypatch.setattr("services.ingestion.poster_render.render_poster_video", fake)
    result = video_render_service.render_ingested_video(
        article_id="x",
        draft=DRAFT,
        image_paths=[str(hero)],
        bgm_path="",
        template=template,
        renderer="python",
    )
    assert result["success"] is True
    assert result["renderer"] == "python"
    assert captured["durations"] == [8.0]


def test_v2_first_frame_is_visible_and_caption_changes_on_cut(template):
    from PIL import ImageChops
    from services.ingestion.poster_render import _PosterSheet

    template = {**template, "copy_strategy": "editorial-v2", "canvas": {"width": 1080, "height": 1440},
                "layout": {"card_top_percent": 22, "card_bottom_percent": 72, "body_top_percent": 74}}
    sheet = _PosterSheet(DRAFT, template, "2026.12.18")
    bright = Image.new("RGB", (640, 420), (250, 220, 160))
    first = sheet.frame(bright, window_enter=0, shot_count=2)
    second = sheet.frame(bright, window_enter=0, shot_count=2, shot_index=1)
    assert first.getpixel((540, 720)) == (250, 220, 160)
    assert second.getpixel((540, 720)) == (250, 220, 160)
    assert ImageChops.difference(first, second).crop((0, 1150, 1080, 1400)).getbbox()
    assert not ImageChops.difference(first, second).crop((0, 0, 1080, 1040)).getbbox()


def test_captions_preserve_each_sentence_with_unequal_counts(template):
    from services.ingestion.poster_render import _editorial_caption

    lines = ["第一句关键证据。", "可在浏览器里看到实际运行结果。", "最后一句说明限制。"]
    for count in [1, 2, 3]:
        pages = [_editorial_caption({"body_lines": lines}, template, i, count) for i in range(count)]
        shown = "".join(run["text"] for page in pages for row in page["lines"] for run in row)
        assert shown == "".join(lines)


def test_only_library_shots_get_archive_disclosure(template, hero):
    props = build_poster_video_props(
        article_id="report", draft=DRAFT, image_paths=[str(hero), str(hero)], durations=[4, 4],
        bgm_path="", template={**template, "archive_indices": [1]}, stage=lambda path, index: path,
    )
    assert [image["caption"]["archive"] for image in props["images"]] == [False, True]


@pytest.mark.parametrize("version", ["editorial-v1", "editorial-v2", "editorial-v3"])
def test_date_and_source_are_never_drawn(template, hero, version):
    from PIL import ImageChops

    spec = {**template, "copy_strategy": version, "chrome": {"badge": "AI NEWS", "issue_label": "BRIEF"}}
    modified = dict(DRAFT, poster_copy=dict(POSTER_COPY, source_label="SOURCE · example.com"))
    with Image.open(hero) as src:
        for render in (render_poster_cover_image, render_poster_body_frame):
            a = render(DRAFT, src, spec, date_text="2026.12.08")
            b = render(modified, src, spec, date_text="2030.01.01")
            assert ImageChops.difference(a, b).getbbox() is None


def test_portrait_keeps_title_and_body_visible_across_cuts(template, hero):
    from PIL import ImageChops
    from services.ingestion.poster_render import _window_box, load_poster_font

    title = ["新工具可以读取画面", "ExampleLongProduct-2026.1中文版", "不用切换窗口"]
    body = ["示例中，玩家遇到不熟悉的敌人时可以询问下一步该往哪里走。", "侧栏可以显示建议。"]
    draft = {"poster_copy": dict(POSTER_COPY, title_lines=title, body_lines=body, strategy_version="editorial-v3")}
    props = build_poster_video_props(
        article_id="test", draft=draft, image_paths=[str(hero)] * 2, durations=[4, 4],
        bgm_path="", template=template, stage=lambda path, _: path,
    )
    left, top, right, bottom = _window_box(template)
    assert [bool(line.get("bar")) for line in props["titleLines"]] == [False, False, True]
    for line in props["titleLines"]:
        assert line["top"] + line["height"] < top
        font = load_poster_font(template["typography"]["title_font_id"], "title", line["fontSize"])
        assert text_width(font, line["text"]) < right - left
    cap = props["images"][0]["caption"]
    box = cap["panel"]
    assert box["top"] > bottom and box["top"] + box["height"] <= 1920 * 0.90
    assert len(cap["lines"]) * cap["lineHeight"] <= box["height"]
    assert "".join(line[0]["text"] for line in cap["lines"]) == "".join(body)
    with Image.open(hero) as source:
        first = render_poster_body_frame(draft, source, template, shot_count=2, window_enter=0)
    second = render_poster_body_frame(draft, Image.new("RGB", (600, 600), "green"), template, shot_index=1, shot_count=2)
    diff = ImageChops.difference(first, second).getbbox()
    assert diff and diff[1] >= top and diff[3] <= bottom
    assert first.getpixel((540, 800)) == (200, 60, 160)


def test_portrait_highlights_are_verbatim_and_independent_for_cover_and_video(template, hero):
    from services.ingestion.poster_render import _portrait_titles

    copy = dict(POSTER_COPY,
                cover_lines=[{"text": "小熊的声音从哪来"}, {"text": "代码生成画面和台词"}, {"text": "改参数就能调整声音"}],
                cover_highlights=["小熊", "画面和台词"],
                title_lines=["阿里发布Qwen-SVG", "约4.57秒语音仅107行代码", "修改代码就能调音"],
                title_highlights=["Qwen", "107"], strategy_version="editorial-v3")
    draft = {"poster_copy": copy}
    props = build_poster_video_props(
        article_id="test", draft=draft, image_paths=[str(hero)], durations=[4], bgm_path="",
        template=template, stage=lambda path, _: path,
    )
    cover = _portrait_titles(resolve_poster_copy(draft), template, cover=True)
    for specs, expected in ((cover, ["小熊", "画面和台词"]), (props["titleLines"], ["Qwen-SVG", "107行代码"])):
        for line in specs:
            assert "".join(run["text"] for run in line["runs"]) == line["text"]
        assert [run["text"] for line in specs for run in line["runs"] if run["tone"] != "plain"] == expected
        assert all(run["tone"] == "plain" for run in specs[-1]["runs"])
    with Image.open(hero) as source:
        rendered = render_poster_cover_image(draft, source, template)
    colors = set(rendered.crop((0, 100, 1080, 300)).getdata())
    assert poster_palette(template)["ice"] in colors and poster_palette(template)["title_gold"] in colors
    disabled = {**template, "typography": {**template["typography"], "highlight_keywords": False}}
    assert all(run["tone"] == "plain" for line in _portrait_titles(copy, disabled) for run in line["runs"])


@pytest.mark.parametrize("titles,expected", [
    (["阿里Qwen发布Qwen-SVG", "约4.57秒语音仅107行代码"], ["Qwen-SVG", "107行代码"]),
    (["三星2026年DRAM份额预计38%", "SK海力士同期预计占28%"], ["38%", "28%"]),
    (["读屏助手推出新功能", "示例耗时约4.57秒"], ["读屏助手", "约4.57秒"]),
    (["OpenAI发布GPT-5.1", "GPT-5.1现已上线"], ["GPT-5.1"]),
    (["苹果发布iPhone 17 Pro", "示例中提升约30%"], ["iPhone 17 Pro", "约30%"]),
])
def test_old_portrait_drafts_preserve_products_quantities_and_repeated_names(template, titles, expected):
    copy = {"title_lines": [*titles, "末行白字蓝底"]}
    specs = video_title_line_specs(copy, template)
    assert [run["text"] for line in specs for run in line["runs"] if run["tone"] != "plain"] == expected


def test_portrait_side_inset_only_removes_symmetric_empty_dark_columns(template, tmp_path):
    from services.ingestion.poster_render import _dark_side_padding

    source = Image.new("RGB", (1000, 600), "#100F18")
    source.paste("teal", (150, 0, 850, 600))
    assert 145 < _dark_side_padding(source) <= 150
    path = tmp_path / "pillarbox.png"
    source.save(path)
    props = build_poster_video_props(
        article_id="test", draft=DRAFT, image_paths=[str(path)], durations=[3], bgm_path="",
        template=template, stage=lambda path, _: path,
    )
    assert props["images"][0]["sideInset"] == _dark_side_padding(source) / source.width
    source.paste("white", (32, 550, 144, 570))
    assert _dark_side_padding(source) == 0
    assert _dark_side_padding(Image.new("RGB", (800, 600), "black")) == 0
    source.paste("white", (0, 0, 150, 600))
    source.paste("white", (850, 0, 1000, 600))
    assert _dark_side_padding(source) == 0


def test_portrait_breaks_at_a_complete_clause_before_splitting_words(template):
    from services.ingestion.poster_render import _portrait_caption

    first = "示例中，玩家在16:9主屏运行游戏，"
    last = "5:9侧边向AI提问。"
    cap = _portrait_caption({"body_lines": [first + last]}, template)
    assert [row[0]["text"] for row in cap["lines"]] == [first, last]
    sentence = "示例中，星空小熊视频的画面和台词都由代码生成。"
    cap = _portrait_caption({"body_lines": [sentence]}, template)
    assert cap["lines"][0][0]["text"] != "示例中，"


@pytest.mark.parametrize("manual", [True, False])
def test_manual_and_preview_paragraphs_keep_punctuation_and_last_condition(template, hero, manual):
    summary = "游戏中，玩家可以直接提问。一边看画面，一边看建议。遇到陌生敌人时，可以问怎么打。无需切屏，也不用截图。使用前需安装软件。"
    draft = {"main_line1": "游戏助手", "summary": summary}
    if manual:
        draft["poster_copy"] = dict(POSTER_COPY, manual_edit=True)
    props = build_poster_video_props(
        article_id="preview", draft=draft, image_paths=[str(hero)], durations=[4.0], bgm_path="",
        template=template, stage=lambda path, _: path,
    )
    shown = "".join(row[0]["text"] for row in props["images"][0]["caption"]["lines"])
    assert shown == summary
    assert draft["summary"] == summary
