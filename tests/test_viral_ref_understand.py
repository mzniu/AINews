from __future__ import annotations

from pathlib import Path

from services.viral_ref.understand import (
    _asr_chunks_from_result,
    align_transcripts,
    enrich_blueprint,
)


def test_asr_chunks_from_dict_and_object():
    chunks = _asr_chunks_from_result(
        {"text": "全文", "segments": [{"start": 0, "end": 1.2, "text": "你好"}]}
    )
    assert chunks == [{"start": 0.0, "end": 1.2, "text": "你好"}]


def test_align_transcripts_by_midpoint():
    segs = [
        {"index": 0, "start_sec": 0, "end_sec": 3, "role": "hook"},
        {"index": 1, "start_sec": 3, "end_sec": 8, "role": "body"},
    ]
    chunks = [
        {"start": 0.2, "end": 2.5, "text": "开头钩子"},
        {"start": 3.1, "end": 6.0, "text": "中段信息"},
    ]
    out = align_transcripts(segs, chunks)
    assert out[0]["transcript"] == "开头钩子"
    assert out[1]["transcript"] == "中段信息"
    edge = align_transcripts(segs, [{"start": 2.8, "end": 3.2, "text": "跨镜"}])
    assert [row["transcript"] for row in edge] == ["", "跨镜"]


def test_enrich_blueprint_uses_hooks(tmp_path: Path, monkeypatch):
    video = tmp_path / "source.mp4"
    video.write_bytes(b"x")
    bp = {
        "version": 1,
        "analyzer": "ffmpeg_scene_v1",
        "segments": [
            {"index": 0, "start_sec": 0, "end_sec": 4, "role": "hook", "keyframe_rel": None},
        ],
        "notes": [],
    }
    monkeypatch.setattr(
        "services.viral_ref.understand.transcribe_video",
        lambda _p: [{"start": 0, "end": 3, "text": "语音一句"}],
    )
    monkeypatch.setattr(
        "services.viral_ref.understand.describe_keyframes",
        lambda segs, _p: [{**segs[0], "visual_intent": "实验室特写", "visual_type": "broll"}],
    )
    out = enrich_blueprint(video, bp)
    assert out["version"] >= 2
    assert out["segments"][0]["transcript"] == "语音一句"
    assert out["segments"][0]["visual_intent"] == "实验室特写"
    assert "asr_vl" in out["analyzer"]
