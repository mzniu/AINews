import json
from types import SimpleNamespace

import pytest

from services.premium_video.qa import apply_assessment, assess, target_lufs_from_plan


def _probe():
    return {"width": 1080, "height": 1920, "fps": 24, "duration": 40}


def test_silence_marks_qa_failed_and_keeps_path():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: True,
        loudness=lambda _path: -16,
    )
    assert result["ok"] is False
    assert result["releaseReady"] is False
    assert "静音" in result["errors"][0]
    job = SimpleNamespace(video_path="/clip.mp4", qa_json="", status="active")
    apply_assessment(job, result)
    assert job.status == "qa_failed"
    assert job.video_path == "/clip.mp4"


def test_duration_outside_the_range_is_only_a_warning():
    probe = dict(_probe())
    probe["duration"] = 91
    result = assess(
        "/clip.mp4",
        probe=lambda _path: probe,
        silence=lambda _path: False,
        loudness=lambda _path: -16,
    )
    assert result["ok"] is True
    assert result["releaseReady"] is False
    assert any("时长" in item for item in result["warnings"])


@pytest.mark.parametrize("duration", [34.9, 55.1])
def test_digital_human_duration_outside_35_to_55_seconds_blocks_qa(duration):
    probe = dict(_probe())
    probe["duration"] = duration
    result = assess(
        "/digital.mp4",
        probe=lambda _path: probe,
        silence=lambda _path: False,
        loudness=lambda _path: -16,
        production_mode="digital_human_news",
    )

    assert result["ok"] is False
    assert any("35 到 55 秒" in item for item in result["errors"])


def test_digital_human_duration_inside_35_to_55_seconds_passes():
    result = assess(
        "/digital.mp4",
        probe=lambda _path: {**_probe(), "duration": 45},
        silence=lambda _path: False,
        loudness=lambda _path: -16,
        production_mode="digital_human_news",
    )

    assert result["ok"] is True
    assert not any("时长" in item for item in result["errors"])


def test_loudness_offset_is_only_a_warning():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -20,
    )
    assert result["ok"] is True
    assert result["releaseReady"] is False
    assert result["warnings"]
    assert result["target_lufs"] == -16


def test_ready_when_the_picture_and_duration_match():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -16,
    )
    job = SimpleNamespace(video_path="/clip.mp4", qa_json="", status="active")
    apply_assessment(job, result)
    assert job.status == "ready"
    assert job.video_path == "/clip.mp4"
    assert result["releaseReady"] is True
    assert result["profile"] == "standard"


def test_douyin_plan_uses_minus_14_lufs_target():
    plan = {"meta": {"platform": "douyin"}}
    assert target_lufs_from_plan(plan) == -14.0
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -14.5,
        target_lufs=target_lufs_from_plan(plan),
    )
    assert result["releaseReady"] is True
    assert not result["warnings"]


def test_douyin_lufs_far_from_target_warns():
    result = assess(
        "/clip.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -20,
        target_lufs=-14,
    )
    assert result["ok"] is True
    assert result["releaseReady"] is False
    assert any("偏离目标 -14" in row for row in result["warnings"])


def test_digital_human_loudness_far_from_target_blocks_release():
    result = assess(
        "/digital.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: -21,
        target_lufs=-16,
        production_mode="digital_human_news",
    )

    assert result["ok"] is False
    assert result["releaseReady"] is False
    assert result["errors"]


def test_digital_human_missing_loudness_measurement_blocks_release():
    result = assess(
        "/digital.mp4",
        probe=lambda _path: _probe(),
        silence=lambda _path: False,
        loudness=lambda _path: (_ for _ in ()).throw(RuntimeError("ffmpeg failed")),
        production_mode="digital_human_news",
    )

    assert result["ok"] is False
    assert result["releaseReady"] is False
    assert result["errors"]


def test_digital_human_missing_audio_stream_blocks_release():
    result = assess(
        "/digital.mp4",
        probe=lambda _path: {**_probe(), "audio_streams": 0},
        silence=lambda _path: False,
        loudness=lambda _path: -16,
        production_mode="digital_human_news",
    )

    assert result["ok"] is False
    assert result["releaseReady"] is False
    assert result["errors"]


def test_delivery_lufs_overrides_platform():
    plan = {"meta": {"platform": "douyin"}, "delivery": {"lufs": -16}}
    assert target_lufs_from_plan(plan) == -16.0


def test_turn_brief_mentions_release_ready_gate():
    from services.premium_video.turns import _turn_brief

    job = SimpleNamespace(
        stage="render",
        video_path="/x.mp4",
        plan_json="{}",
        timeline_json="{}",
        qa_json=json.dumps(
            {
                "ok": True,
                "releaseReady": False,
                "warnings": ["时长不在 30 到 60 秒"],
                "target_lufs": -16,
                "measured_lufs": -16,
                "profile": "standard",
            },
            ensure_ascii=False,
        ),
    )
    text = _turn_brief(job, "发布")
    assert "releaseReady" in text
    assert "时长" in text


def test_digital_human_news_render_uses_dedicated_composition(monkeypatch, tmp_path):
    from PIL import Image
    import services.premium_video.qa as qa

    evidence = tmp_path / "evidence.png"
    Image.new("RGB", (320, 180), "white").save(evidence)
    audio = tmp_path / "voice.mp3"
    audio.write_bytes(b"voice")
    avatar = tmp_path / "avatar.mp4"
    avatar.touch()
    job = SimpleNamespace(
        id="job-1",
        plan_json=json.dumps({
            "production_mode": "digital_human_news",
            "title": "专用组合测试",
            "lines": [{
                "id": "line-1",
                "text": "测试口播",
                "chapter": "evidence",
                "on_camera": False,
                "source_article_id": "article-1",
                "evidence_asset_id": "image-1",
                "visual": {
                    "type": "image",
                    "image_id": "image-1",
                    "crop": {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6},
                },
            }],
        }, ensure_ascii=False),
        timeline_json=json.dumps({
            "lines": [{"id": "line-1", "duration": 4, "audio_path": str(audio)}],
            "avatar": {"path": str(avatar), "audio_path": str(audio), "video_seconds": 4.24},
        }),
        materials_json=json.dumps({
            "articles": [{"id": "article-1", "title": "来源稿", "source_url": "https://example.test"}],
            "images": [{"id": "image-1", "source_title": "公告截图", "source_url": "https://example.test/image", "local_path": str(evidence)}],
        }, ensure_ascii=False),
        qa_json="",
        video_path="",
        status="working",
    )
    calls = []
    normalized = []
    output = tmp_path / "digital.mp4"
    monkeypatch.setattr(qa, "cut_file", lambda _job_id: output)
    def render(props, path, **kwargs):
        calls.append((props, path, kwargs))
        path.touch()

    monkeypatch.setattr(qa, "render_narrated_cut", render)
    monkeypatch.setattr(qa, "normalize_render_loudness", lambda path, target: normalized.append((path, target)))
    monkeypatch.setattr(qa, "assess", lambda *args, **kwargs: {"ok": True, "errors": [], "warnings": [], "releaseReady": True})

    qa.apply_render(None, job)

    assert len(calls) == 1
    props, rendered_path, kwargs = calls[0]
    assert rendered_path.name == output.name and output.is_file()
    assert kwargs["composition"] == "DigitalHumanNews"
    assert props["composition"] == "DigitalHumanNews"
    assert props["title"] == "专用组合测试"
    assert props["clips"][0]["visual"]["source_width"] == 320
    assert props["clips"][0]["visual"]["source_height"] == 180
    assert props["clips"][0]["visual"]["crop"] == {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6}
    assert normalized == [(rendered_path, -16.0)]


def test_loudness_normalization_failure_marks_render_as_qa_failed(monkeypatch, tmp_path):
    from PIL import Image
    import services.premium_video.qa as qa

    evidence = tmp_path / "evidence.png"
    Image.new("RGB", (320, 180), "white").save(evidence)
    audio = tmp_path / "voice.mp3"
    audio.write_bytes(b"voice")
    avatar = tmp_path / "avatar.mp4"
    avatar.touch()
    job = SimpleNamespace(
        id="job-normalize-failure",
        plan_json=json.dumps({"production_mode": "digital_human_news", "lines": [{
            "id": "line-1", "text": "口播", "chapter": "evidence", "on_camera": False,
            "source_article_id": "article-1", "evidence_asset_id": "image-1",
            "visual": {"type": "image", "image_id": "image-1"},
        }]}),
        timeline_json=json.dumps({
            "lines": [{"id": "line-1", "duration": 40, "audio_path": str(audio)}],
            "avatar": {"path": str(avatar), "audio_path": str(audio), "video_seconds": 40.24},
        }),
        materials_json=json.dumps({
            "articles": [{"id": "article-1", "title": "Source", "source_url": "https://example.test"}],
            "images": [{"id": "image-1", "source_title": "Evidence", "source_url": "https://example.test/image", "local_path": str(evidence)}],
        }),
        qa_json="", video_path="", status="working",
    )
    output = tmp_path / "digital.mp4"
    monkeypatch.setattr(qa, "cut_file", lambda _job_id: output)
    monkeypatch.setattr(qa, "render_narrated_cut", lambda _props, path, **_kwargs: path.touch())
    monkeypatch.setattr(qa, "normalize_render_loudness", lambda *_args: (_ for _ in ()).throw(RuntimeError("ffmpeg failed")))
    monkeypatch.setattr(qa, "assess", lambda *_args, **_kwargs: {
        "ok": True, "errors": [], "warnings": [], "releaseReady": True,
    })

    qa.apply_render(None, job)

    result = json.loads(job.qa_json)
    assert job.status == "qa_failed"
    assert job.video_path == str(output)
    assert result["ok"] is False
    assert result["releaseReady"] is False
    assert result["errors"]


def test_digital_render_qc_requires_the_full_video_track_even_with_legacy_avatar_clips(tmp_path):
    from services.premium_video.qa import digital_render_asset_errors

    avatar = tmp_path / "avatar.mp4"
    audio = tmp_path / "narration.wav"
    avatar.touch()
    audio.touch()
    props = {
        "clips": [{"on_camera": True, "avatar_path": str(avatar)}],
        "narration_path": str(audio), "narration_seconds": 40, "avatar_seconds": 39,
    }
    assert any("全片数字人视频不存在" in error for error in digital_render_asset_errors(props))
    props["avatar_path"] = str(avatar)
    assert any("短于全片口播" in error for error in digital_render_asset_errors(props))
    props["avatar_seconds"] = 40.24
    assert digital_render_asset_errors(props) == []
