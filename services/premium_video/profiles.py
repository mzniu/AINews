"""Presenter profiles used by premium videos."""
from __future__ import annotations

from sqlalchemy.orm import Session

from src.db.models.premium_video import PresenterProfile

PRESET_VOICES = (
    "zh-CN-YunyangNeural",
    "zh-CN-XiaoxiaoNeural",
    "zh-CN-YunxiNeural",
)
_VIDEO_ENGINES = {"musetalk", "wav2lip"}


def save_profile(session: Session, payload: dict) -> PresenterProfile:
    engine = str(payload.get("engine") or "auto").strip()
    avatar_kind = str(payload.get("avatar_kind") or "").strip()
    voice_kind = str(payload.get("voice_kind") or "").strip()
    if engine == "echomimic" and avatar_kind != "image":
        raise ValueError("echomimic 只能配图片")
    if engine in _VIDEO_ENGINES and avatar_kind != "video":
        raise ValueError(f"{engine} 只能配视频")
    if engine not in {"auto", "echomimic", *_VIDEO_ENGINES}:
        raise ValueError(f"未知引擎: {engine}")
    if avatar_kind not in {"image", "video"}:
        raise ValueError("形象必须是图片或视频")
    if voice_kind == "clone" and not str(payload.get("reference_audio_path") or "").strip():
        raise ValueError("clone 必须有参考音")
    if voice_kind not in {"clone", "preset"}:
        raise ValueError("声音类型必须是 clone 或 preset")
    preset = str(payload.get("preset_voice_id") or PRESET_VOICES[0]).strip()
    if voice_kind == "preset" and preset not in PRESET_VOICES:
        raise ValueError("预置音色不在清单里")
    batch = int(payload.get("batch_size") or 4)
    if batch < 1 or batch > 32:
        raise ValueError("batch_size 必须在 1 到 32")
    profile = PresenterProfile(
        name=str(payload.get("name") or ""),
        avatar_kind=avatar_kind,
        avatar_path=str(payload.get("avatar_path") or ""),
        voice_kind=voice_kind,
        reference_audio_path=str(payload.get("reference_audio_path") or ""),
        preset_voice_id=preset if voice_kind == "preset" else "",
        engine=engine,
        mode=str(payload.get("mode") or "ai"),
        use_super_resolution=bool(payload.get("use_super_resolution") or False),
        use_action_generalization=bool(payload.get("use_action_generalization") or False),
        batch_size=batch,
        test_status="untested",
    )
    session.add(profile)
    session.flush()
    return profile


def list_selectable_profiles(session: Session) -> list[PresenterProfile]:
    return (
        session.query(PresenterProfile)
        .filter(PresenterProfile.test_status == "passed")
        .all()
    )


TEST_SENTENCE = "今天用一句话，试听这个主播的声音和口型。"


def resolve_test_engine(profile: PresenterProfile) -> str:
    if profile.engine == "auto":
        return "echomimic" if profile.avatar_kind == "image" else "musetalk"
    return profile.engine


def run_profile_test(session: Session, profile_id: str, *, synthesize, lipsync) -> PresenterProfile:
    profile = session.get(PresenterProfile, profile_id)
    if profile is None:
        raise ValueError("方案不存在")
    profile.test_status = "testing"
    profile.resolved_engine = resolve_test_engine(profile)
    try:
        audio = synthesize(profile, TEST_SENTENCE)
        video = lipsync(profile, audio)
    except Exception as exc:
        profile.test_status = "failed"
        profile.resolved_engine = ""
        profile.error = str(exc)
        session.flush()
        return profile
    profile.sample_audio_path = str(audio or "")
    profile.sample_video_path = str(video or "")
    profile.test_status = "passed"
    profile.error = ""
    session.flush()
    return profile
