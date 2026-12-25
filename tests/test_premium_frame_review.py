import json
from pathlib import Path
from types import SimpleNamespace

from services.premium_video.frame_review import build_checklist, choose_frames, review_frames


def _plan_with_two_chapters(count: int = 6):
    lines = [{"id": f"l{index}"} for index in range(1, count + 1)]
    half = count // 2
    return {
        "lines": lines,
        "chapters": [
            {"id": "c1", "title": "事实", "line_ids": [f"l{index}" for index in range(1, half + 1)], "effect": "image_entrance", "copy": "铺事实"},
            {
                "id": "c2",
                "title": "观点",
                "line_ids": [f"l{index}" for index in range(half + 1, count + 1)],
                "effect": "kinetic_title",
                "headline": "争抢天才",
                "copy": "这一章是判断",
            },
        ],
    }


def _props(count: int = 6):
    return {
        "clips": [
            {"id": f"l{index}", "start": (index - 1) * 2.2, "duration": 2.0, "text": f"句{index}"}
            for index in range(1, count + 1)
        ]
    }


def test_long_films_sample_one_frame_per_chapter():
    points = choose_frames(_plan_with_two_chapters(10), _props(10))
    assert any(row.get("second") == 0 and row.get("slot") == "cover" for row in points)
    assert any(row.get("slot") == "cta" for row in points)
    chapters = {row["chapter"] for row in points if row.get("slot") not in ("cover", "hook", "cta")}
    assert chapters >= {"事实", "观点"}
    kinetic = [row for row in points if row.get("effect") == "kinetic_title"]
    assert kinetic and kinetic[0]["headline"] == "争抢天才"
    assert len(points) <= 8


def test_choose_frames_includes_cover_and_cta_on_short_film():
    points = choose_frames(_plan_with_two_chapters(4), _props(4))
    assert any(row["second"] == 0 for row in points)
    assert max(row["second"] for row in points) >= 6.0


def test_checklist_flags_subtitle_problems():
    frames = [
        {"slot": "cover", "second": 0, "problem": "没有问题", "text_ok": True},
        {"slot": "cta", "second": 8.5, "problem": "字幕挡住主体"},
    ]
    checklist = build_checklist(frames)
    assert checklist["cover_readable"] is True
    assert checklist["subtitle_safe"] is False


def test_review_writes_frames_and_stops_after_three_looks(monkeypatch, tmp_path):
    video = tmp_path / "film.mp4"
    video.write_bytes(b"film")
    workspace = tmp_path / "workspace"
    job = SimpleNamespace(
        id="job1",
        video_path=str(video),
        plan_json=json.dumps(_plan_with_two_chapters(), ensure_ascii=False),
        timeline_json="{}",
        materials_json="{}",
    )
    monkeypatch.setattr(
        "services.premium_video.frame_review.build_narrated_cut_props",
        lambda _job: _props(),
    )

    def grab(_video, _second, dest: Path):
        dest.write_bytes(b"jpeg")

    def look(_frame, _image):
        return {"effect_visible": False, "text_ok": False, "problem": "大字出画了"}

    first = review_frames(job, workspace=workspace, grab=grab, look=look)
    assert first["ok"] is True
    assert "checklist" in first
    assert first["checklist"]["cover_readable"] is False
    assert (workspace / "reviews" / "frame-01.jpg").is_file()
    assert "大字出画了" in first["note"]
    assert "再出片" in first["note"]
    assert json.loads(job.plan_json)["review_passes"] == 1

    second = review_frames(job, workspace=workspace, grab=grab, look=look)
    assert "再出片" in second["note"]
    third = review_frames(job, workspace=workspace, grab=grab, look=look)
    assert "不要再自动出片" in third["note"]
    assert json.loads(job.plan_json)["review_passes"] == 3


def test_review_reports_when_vision_profile_missing(monkeypatch, tmp_path):
    video = tmp_path / "film.mp4"
    video.write_bytes(b"film")
    workspace = tmp_path / "workspace"
    job = SimpleNamespace(
        id="job-vision",
        video_path=str(video),
        plan_json=json.dumps(_plan_with_two_chapters(4), ensure_ascii=False),
        timeline_json="{}",
        materials_json="{}",
    )
    monkeypatch.setattr(
        "services.premium_video.frame_review.build_narrated_cut_props",
        lambda _job: _props(4),
    )
    monkeypatch.setattr(
        "services.model_config.registry.get_vision_client",
        lambda: (None, None),
    )

    def grab(_video, _second, dest: Path):
        dest.write_bytes(b"jpeg")

    result = review_frames(job, workspace=workspace, grab=grab)
    assert result["ok"] is True
    assert any("视觉未分析" in (row.get("problem") or "") for row in result["frames"])
    assert "不要用 read_image" in result["note"]


def test_look_review_frame_rejects_missing_path():
    from services.premium_video.frame_review import look_review_frame

    result = look_review_frame(r"C:\missing\frame-01.jpg")
    assert result["ok"] is False
    assert "找不到" in result["note"]


def test_review_without_a_film_does_not_invent_frames():
    job = SimpleNamespace(id="job2", video_path="", plan_json="{}", timeline_json="{}", materials_json="{}")
    result = review_frames(job, workspace=None, grab=lambda *_args: None, look=lambda *_args: {})
    assert result["ok"] is False
    assert result["frames"] == []
    assert "还没有成片" in result["note"]


def test_director_is_told_to_review_frames_after_the_film():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    catalog = Path("services/premium_video/skills.py").read_text(encoding="utf-8")
    guide = Path("services/premium_video/skills/frame_review.md").read_text(encoding="utf-8")
    assert "review_frames" in source
    assert "premium_review_frames" in source
    assert "frame_review.md" in source
    assert "review_frames" in catalog
    assert "抽帧" in guide
    assert "checklist" in guide
    for word in ("edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
