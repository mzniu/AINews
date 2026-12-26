import json
from types import SimpleNamespace

from services.premium_video.render_props import build_digital_human_news_props


def test_digital_human_props_keep_evidence_and_presenter_contract():
    job = SimpleNamespace(
        id="job-1",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "title": "新方案来了",
            "title_lines": ["新方案", "现在发布", "影响几何"],
            "template_id": "tech_news_poster",
            "meta": {"series": "AI 观察", "presenter": "小安"},
            "lines": [{
                "id": "l1",
                "text": "公司公布新方案",
                "chapter": "evidence",
                "kind": "fact",
                "on_camera": True,
                "source_article_id": "a1",
                "evidence_asset_id": "img1",
                "visual": {
                    "type": "image",
                    "image_id": "img1",
                    "crop": {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6},
                },
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({
            "lines": [{
                "id": "l1",
                "duration": 4,
                "audio_path": "",
                "avatar_path": "avatar.mp4",
                "avatar_start": 2.25,
            }],
        }),
        materials_json=json.dumps({
            "articles": [{"id": "a1", "title": "来源文章", "loaded": True, "text": "公司公布新方案"}],
            "images": [{
                "id": "img1",
                "source_title": "官方公告截图",
                "source_url": "https://example.test/notice",
                "local_path": "shot.png",
            }],
        }, ensure_ascii=False),
    )

    props = build_digital_human_news_props(job)

    assert props["composition"] == "DigitalHumanNews"
    assert (props["width"], props["height"], props["fps"]) == (1080, 1920, 24)
    assert props["series"] == "AI 观察"
    assert props["presenter"] == "小安"
    assert props["titleLines"] == ["新方案", "现在发布", "影响几何"]
    assert props["clips"][0]["chapter"] == "evidence"
    assert props["clips"][0]["on_camera"] is True
    assert props["clips"][0]["avatar_start"] == 2.25
    assert props["clips"][0]["visual"]["source_label"] == "官方公告截图"
    assert props["clips"][0]["visual"]["source_url"] == "https://example.test/notice"
    assert props["clips"][0]["visual"]["crop"] == {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6}


def test_digital_human_duration_rounds_up_to_cover_the_last_audio_frame():
    job = SimpleNamespace(
        id="job-duration",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "lines": [{
                "id": "last-line",
                "text": "鏍锋湰",
                "chapter": "ending",
                "kind": "fact",
                "on_camera": False,
                "source_article_id": "",
                "visual": {"type": "card", "text": "鏍锋湰"},
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [{"id": "last-line", "duration": 4.01, "audio_path": "voice.mp3"}]}),
        materials_json="{}",
    )

    props = build_digital_human_news_props(job)

    assert props["duration"] == 84 / 24


def test_digital_human_props_include_source_dimensions_for_crop(tmp_path):
    from PIL import Image

    image_path = tmp_path / "evidence.png"
    Image.new("RGB", (320, 180), "white").save(image_path)
    job = SimpleNamespace(
        id="job-2",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "lines": [{
                "id": "evidence-1",
                "text": "来源画面",
                "chapter": "evidence",
                "kind": "fact",
                "on_camera": False,
                "source_article_id": "article-1",
                "evidence_asset_id": "image-1",
                "visual": {
                    "type": "image",
                    "image_id": "image-1",
                    "crop": {"x": 0.1, "y": 0.2, "width": 0.6, "height": 0.5},
                },
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [{"id": "evidence-1", "duration": 3}]}),
        materials_json=json.dumps({
            "articles": [{"id": "article-1", "title": "来源", "source_url": "https://example.test"}],
            "images": [{"id": "image-1", "local_path": str(image_path)}],
        }, ensure_ascii=False),
    )

    props = build_digital_human_news_props(job)

    assert props["clips"][0]["visual"]["source_width"] == 320
    assert props["clips"][0]["visual"]["source_height"] == 180


def test_unavailable_decorative_image_uses_verified_motion_and_keeps_evidence_required(tmp_path):
    from PIL import Image

    from services.premium_video.render_props import attach_image_paths

    local_image = tmp_path / "available.png"
    Image.new("RGB", (40, 40)).save(local_image)
    lines = [
        {"id": "cover", "text": "共收到29份报告", "source_article_id": "article",
         "visual": {"type": "image", "image_id": "optional"}},
        {"id": "photo", "text": "官方发布报告", "source_article_id": "article",
         "visual": {"type": "image", "image_id": "available"}},
        {"id": "evidence", "text": "官方公布报告", "source_article_id": "article", "evidence_asset_id": "required",
         "visual": {"type": "image", "image_id": "required"}},
    ]
    job = SimpleNamespace(
        plan_json=json.dumps({"production_mode": "digital_human_news", "lines": lines}),
        timeline_json="{}",
        materials_json=json.dumps({
            "articles": [{"id": "article", "loaded": True, "text": "官方确认收到29份报告。"}],
            "images": [{"id": "optional", "path": str(tmp_path / "missing.png")},
                       {"id": "available", "path": str(local_image)}, {"id": "required"}],
        }),
    )

    props = attach_image_paths(SimpleNamespace(get=lambda *_: None), build_digital_human_news_props(job))
    decorative, available, evidence = [clip["visual"] for clip in props["clips"]]
    assert decorative["type"] == "card" and not decorative.get("path")
    assert decorative["motion"] == {"label": "共收到29份报告", "number": "29", "unit": "份", "qualifier": ""}
    assert available["type"] == "image" and available["path"] == str(local_image)
    assert evidence["type"] == "image" and not evidence.get("path")


def test_digital_human_props_resolve_persisted_bgm_and_build_ducking_curve(monkeypatch, tmp_path):
    music = tmp_path / "AINews-Ignition.mp3"
    music.write_bytes(b"music")
    monkeypatch.setattr(
        "src.utils.paths.resolve_local_asset_path",
        lambda path: music if path == "static/music/AINews-Ignition.mp3" else None,
    )
    job = SimpleNamespace(
        id="job-bgm",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "bgm": {
                "mode": "topic",
                "asset": "static/music/AINews-Ignition.mp3",
                "topic": "release",
            },
            "lines": [{
                "id": "spoken",
                "text": "公司公布新方案",
                "chapter": "fact",
                "kind": "fact",
                "on_camera": False,
                "source_article_id": "article-1",
                "visual": {"type": "card", "text": "新方案"},
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [{
            "id": "spoken", "duration": 3, "audio_path": "voice.mp3",
        }]}),
        materials_json="{}",
    )

    props = build_digital_human_news_props(job)

    assert props["bgm_path"] == str(music)
    assert len(props["bgm_volume_curve"]["frames"]) >= 2
    assert props["bgm_volume_curve"]["frames"][-1] == round(props["duration"] * props["fps"])
    assert min(props["bgm_volume_curve"]["volumes"]) == 0
    assert max(props["bgm_volume_curve"]["volumes"]) > 0
    assert min(props["bgm_volume_curve"]["volumes"]) < max(props["bgm_volume_curve"]["volumes"])


def test_digital_human_props_render_without_bgm_when_selection_is_off():
    job = SimpleNamespace(
        id="job-no-bgm",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "bgm": {"mode": "off", "asset": ""},
            "lines": [{
                "id": "line-1",
                "text": "新方案发布",
                "chapter": "opening",
                "kind": "fact",
                "on_camera": False,
                "source_article_id": "article-1",
                "visual": {"type": "card", "text": "新方案发布"},
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [{"id": "line-1", "duration": 3, "audio_path": "voice.mp3"}]}),
        materials_json="{}",
    )

    props = build_digital_human_news_props(job)

    assert props["bgm_path"] == ""
    assert not any(props["bgm_volume_curve"]["volumes"])


def test_legacy_talking_news_without_a_music_record_gets_a_bed_on_render():
    job = SimpleNamespace(
        entry_article_id="old-agent-plan",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "meta": {"route": "talking_news"},
            "lines": [{"id": "spoken", "text": "新模型上线"}],
        }),
        timeline_json=json.dumps({"lines": [{"id": "spoken", "duration": 4, "audio_path": "voice.wav"}]}),
        materials_json="{}",
    )
    props = build_digital_human_news_props(job)
    assert props["bgm_path"].endswith(".mp3")
    assert max(props["bgm_volume_curve"]["volumes"]) > 0


def test_news_music_is_matched_to_the_continuous_voice_even_without_line_audio(monkeypatch, tmp_path):
    import math

    from services.premium_video import audio_mix

    narration = tmp_path / "narration.wav"
    narration.touch()
    music = tmp_path / "REVENGE.mp3"
    music.touch()
    monkeypatch.setattr("src.utils.paths.resolve_local_asset_path", lambda path: music)
    job = SimpleNamespace(
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "bgm": {"asset": "static/music/REVENGE.mp3", "profile": "news_energetic"},
            "lines": [{"id": "spoken", "text": "新模型上线"}],
        }),
        timeline_json=json.dumps({
            "lines": [{"id": "spoken", "duration": 4}],
            "avatar": {"audio_path": str(narration)},
        }),
        materials_json="{}",
    )
    for music_lufs in (-6, -13):
        def measure(path, **kwargs):
            return -25 if str(path) == str(narration) else music_lufs

        monkeypatch.setattr(audio_mix, "measure_loudness", measure)
        props = build_digital_human_news_props(job)
        gain = max(props["bgm_volume_curve"]["volumes"])
        assert abs(music_lufs + 20 * math.log10(gain) - (-34)) < 0.1


def test_digital_human_render_props_stage_one_continuous_av_and_pick_only_verified_numbers(tmp_path):
    from services.premium_video.render_props import _stage_for_render

    avatar, audio = (tmp_path / name for name in ("presenter.mp4", "narration.wav"))
    avatar.touch()
    audio.touch()
    job = SimpleNamespace(
        id="job-motion",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "lines": [
                {"id": "a", "on_camera": True, "text": "大约1.5万条消息", "source_article_id": "a1",
                 "visual": {"type": "card", "text": "留言板消息", "value": "1.5万条"}},
                {"id": "b", "on_camera": True, "text": "模型仍在测试", "source_article_id": "a1",
                 "visual": {"type": "card", "text": "模型仍在测试", "value": "60万参数"}},
                {"id": "c", "on_camera": True, "text": "证据就在这里", "source_article_id": "a1",
                 "evidence_asset_id": "image-1", "visual": {"type": "image", "image_id": "image-1"}},
            ],
        }, ensure_ascii=False),
        timeline_json=json.dumps({
            "lines": [{"id": line_id, "duration": 3} for line_id in ("a", "b", "c")],
            "avatar": {"path": str(avatar), "audio_path": str(audio), "video_seconds": 9.7, "narration_seconds": 9.4},
        }),
        materials_json=json.dumps({
            "articles": [{"id": "a1", "loaded": True, "text": "一共大约1.5万条消息。另一组模型有160万参数。"}],
        }, ensure_ascii=False),
    )

    props = build_digital_human_news_props(job)
    staged = _stage_for_render(props, tmp_path / "remotion")

    assert props["avatar_path"] == str(avatar)
    assert props["narration_path"] == str(audio)
    assert staged["avatar_path"].startswith("runtime/premium/")
    assert staged["narration_path"].startswith("runtime/premium/")
    assert props["clips"][0]["visual"]["motion"] == {
        "label": "留言板消息", "number": "1.5", "unit": "万条", "qualifier": "大约",
    }
    assert props["clips"][1]["visual"]["motion"] == {"label": "模型仍在测试"}
    assert props["clips"][2]["visual"]["type"] == "image"
    assert "motion" not in props["clips"][2]["visual"]


def test_digital_human_composition_is_registered():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "remotion/src"
    source = (root / "Root.tsx").read_text(encoding="utf-8")
    assert 'id="DigitalHumanNews"' in source
    assert "DigitalHumanNews" in (root / "compositions/DigitalHumanNews.tsx").read_text(encoding="utf-8")


def test_digital_human_avatar_video_uses_clip_relative_time():
    from pathlib import Path
    import re

    source = (Path(__file__).resolve().parents[1] / "remotion/src/compositions/DigitalHumanNews.tsx").read_text(encoding="utf-8")
    avatar_block = source.split("{avatar_path ? (", 1)[1].split(") : null}", 1)[0]
    assert "<PresenterWindow path={avatar_path}" in avatar_block
    assert re.search(
        r"<Sequence[\s\S]*?from=\{Math\.round\(clip\.start \* fps\)\}[\s\S]*?durationInFrames=\{Math\.max\(1, Math\.round\(clip\.duration \* fps\)\)\}[\s\S]*?<PresenterWindow[\s\S]*?</Sequence>",
        avatar_block,
    )
    assert "startFrame={Math.round((clip.avatar_start ?? 0) * fps)}" in avatar_block


def test_digital_human_composition_uses_safe_margins_and_holds_the_previous_shot_in_gaps():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "remotion/src/compositions/DigitalHumanNews.tsx").read_text(encoding="utf-8")
    assert "let previousClip" in source
    assert "time < item.start" in source
    assert "const safeRight = width * 0.12" in source
    assert "const avatarRight = width * 0.06" in source
    assert "const avatarSize = Math.round(width * 0.3)" in source
    assert "maxWidth: avatarSize + 96" in source
    assert "caption" in source and "aiDisclosure" in source


def test_digital_human_speeds_up_voice_and_avatar_together_and_compresses_timeline():
    job = SimpleNamespace(
        id="job-fast-voice",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "lines": [
                {"id": "first", "text": "第一段", "on_camera": True, "visual": {"type": "card", "text": "第一段"}},
                {"id": "second", "text": "第二段", "on_camera": False, "visual": {"type": "card", "text": "第二段"}},
            ],
        }, ensure_ascii=False),
        timeline_json=json.dumps({"lines": [
            {"id": "first", "duration": 10, "audio_path": "first.wav", "avatar_path": "first.mp4", "avatar_start": 2.5, "words": [{"text": "开场", "start": 2, "end": 3}]},
            {"id": "second", "duration": 5, "audio_path": "second.wav"},
        ]}),
        materials_json="{}",
    )

    props = build_digital_human_news_props(job)

    assert props["playbackRate"] == 1.15
    assert props["clips"][0]["start"] == 0
    assert props["clips"][0]["duration"] == 10 / 1.15
    assert props["clips"][1]["start"] == 10.2 / 1.15
    assert props["clips"][1]["duration"] == 5 / 1.15
    assert props["clips"][0]["avatar_start"] == 2.5
    assert props["clips"][0]["words"][0]["start"] == 2 / 1.15
    assert props["clips"][0]["words"][0]["end"] == 3 / 1.15
    assert props["duration"] == 318 / 24


def test_digital_human_composition_uses_playback_rate_and_larger_lower_avatar():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "remotion/src/compositions/DigitalHumanNews.tsx").read_text(encoding="utf-8")
    audio_block = source.split("<Audio", 1)[1].split("/>", 1)[0]
    assert "src={resolveMediaSrc(narration_path)}" in audio_block
    assert "playbackRate={playbackRate}" in audio_block
    assert "preservePitch" in audio_block
    assert 'src={resolveMediaSrc(path)} startFrom={startFrame} playbackRate={playbackRate}' in source
    assert "width * 0.34" in source
    assert "const avatarBottom = height * 0.055" in source
    assert "const ideal = index === 1 ? 96 : 82" in source
    assert "canvas.measureText(line).width" in source
    assert "fontSize: videoStyle ? page.size : 52" in source
    assert "<DigitalNewsMotion" in source


def test_digital_human_avatar_window_is_thirty_percent_width_with_face_zoom():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "remotion/src/compositions/DigitalHumanNews.tsx").read_text(encoding="utf-8")

    assert "const avatarSize = Math.round(width * 0.3)" in source
    assert "transform: 'scale(1.4)'" in source
    assert "transformOrigin: '50% 40%'" in source
    assert "objectPosition: '50% 42%'" in source
    assert "const avatarBottom = height * 0.055" in source


def test_digital_human_background_and_title_have_poster_style_motion():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "remotion/src/compositions/DigitalHumanNews.tsx").read_text(encoding="utf-8")

    assert "backgroundImage:" in source
    assert "backgroundPosition:" in source
    assert "Math.sin(" in source
    assert "titleProgress" in source
    assert "titleSweep" in source
    assert "skewX(-22deg)" in source
    assert "titleLines?: string[]" in source
    assert "visibleTitleLines.map" in source
    assert "const headlineFor = (value: string): string" in source
    assert "const step = 40 * width / 1080" in source
    assert "rgba(218,228,255,0.32)" in source
    assert "const lightPoints = Array.from({length: 8}" in source
    assert "[0.07, 0.16, 0.73, 0.84, 0.95]" in source
    assert "lightPoints.map" in source
    assert "replace(/[ \\t]+/g, ' ')" in source
    assert "whiteSpace: 'nowrap'" in source


def test_digital_human_production_actions_can_run_after_install_acceptance(monkeypatch):
    from services.premium_video.skills import run_production

    job = SimpleNamespace(
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "lines": [{"id": "line-1", "on_camera": True}],
        }),
        stage="plan",
        error="",
    )
    calls = []
    monkeypatch.setattr(
        "services.premium_video.skills._call",
        lambda module, function, session, current_job: calls.append((module, function)),
    )

    notes = run_production(None, job, [{"skill": "avatar"}])

    assert calls == [("avatar", "apply_avatar")]
    assert notes == ["已做出镜"]


def test_digital_human_director_prompt_allows_the_validated_production_flow():
    from services.premium_video.turns import DIRECTOR_PROMPT

    assert "计划通过校验后，数字人口播可以执行配音、口型和出片" in DIRECTOR_PROMPT
    assert "title_lines" in DIRECTOR_PROMPT
    assert "on_camera=true" in DIRECTOR_PROMPT
    assert "当前数字人口播仍按阶段开放" not in DIRECTOR_PROMPT
