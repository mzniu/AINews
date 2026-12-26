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


def is_voice_only(profile: PresenterProfile) -> bool:
    return profile.avatar_kind == "none" or profile.engine == "voice"


def split_passed_profiles(session: Session) -> tuple[set[str], set[str]]:
    """Return passed avatar-profile ids and passed voice-only ids."""
    avatar_ids: set[str] = set()
    voice_ids: set[str] = set()
    for row in session.query(PresenterProfile).filter_by(test_status="passed").all():
        if is_voice_only(row):
            voice_ids.add(row.id)
        else:
            avatar_ids.add(row.id)
    return avatar_ids, voice_ids


_AUDITION_FIELDS = (
    "avatar_kind",
    "avatar_path",
    "voice_kind",
    "reference_audio_path",
    "preset_voice_id",
    "engine",
    "mode",
    "use_super_resolution",
    "use_action_generalization",
    "batch_size",
)


def _assign_profile(profile: PresenterProfile, payload: dict) -> None:
    engine = str(payload.get("engine") or "auto").strip()
    avatar_kind = str(payload.get("avatar_kind") or "").strip()
    voice_kind = str(payload.get("voice_kind") or "").strip()
    voice_only = avatar_kind == "none" or engine == "voice"
    if voice_only:
        avatar_kind = "none"
        engine = "voice"
    else:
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
    profile.name = str(payload.get("name") or "")
    profile.avatar_kind = avatar_kind
    profile.avatar_path = "" if voice_only else str(payload.get("avatar_path") or "")
    profile.voice_kind = voice_kind
    profile.reference_audio_path = str(payload.get("reference_audio_path") or "")
    profile.preset_voice_id = preset if voice_kind == "preset" else ""
    profile.engine = engine
    profile.mode = str(payload.get("mode") or "ai")
    profile.use_super_resolution = bool(payload.get("use_super_resolution") or False)
    profile.use_action_generalization = bool(payload.get("use_action_generalization") or False)
    profile.batch_size = batch
    if "likeness_authorized" in payload:
        profile.likeness_authorized = bool(payload.get("likeness_authorized"))


def save_profile(session: Session, payload: dict) -> PresenterProfile:
    profile = PresenterProfile(test_status="untested")
    _assign_profile(profile, payload)
    session.add(profile)
    session.flush()
    return profile


def update_profile(session: Session, profile_id: str, payload: dict) -> PresenterProfile:
    """Update one host. A change that affects the audition clears the old result."""
    profile = session.get(PresenterProfile, profile_id)
    if profile is None:
        raise ValueError("方案不存在")
    before = tuple(getattr(profile, name) for name in _AUDITION_FIELDS)
    voice_before = tuple(getattr(profile, name) for name in ("voice_kind", "reference_audio_path", "preset_voice_id"))
    avatar_before = tuple(getattr(profile, name) for name in (
        "avatar_kind",
        "avatar_path",
        "engine",
        "resolved_engine",
        "mode",
        "use_super_resolution",
        "use_action_generalization",
        "batch_size",
    ))
    _assign_profile(profile, payload)
    after = tuple(getattr(profile, name) for name in _AUDITION_FIELDS)
    voice_changed = voice_before != tuple(
        getattr(profile, name) for name in ("voice_kind", "reference_audio_path", "preset_voice_id")
    )
    avatar_changed = avatar_before != tuple(getattr(profile, name) for name in (
        "avatar_kind",
        "avatar_path",
        "engine",
        "resolved_engine",
        "mode",
        "use_super_resolution",
        "use_action_generalization",
        "batch_size",
    ))
    if before != after:
        profile.test_status = "untested"
        profile.resolved_engine = ""
        profile.sample_audio_path = ""
        profile.sample_video_path = ""
        profile.error = ""
    if voice_changed or avatar_changed:
        _invalidate_profile_jobs(session, profile_id, voice=voice_changed, avatar=avatar_changed)
    session.flush()
    return profile


def _finished_remake(job) -> bool:
    from services.premium_video.jobs import production_mode_for_job
    from services.premium_video.plan import REMAKE_MODE

    return job.status == "ready" and production_mode_for_job(job) == REMAKE_MODE


def _invalidate_profile_jobs(session: Session, profile_id: str, *, voice: bool, avatar: bool) -> None:
    from services.premium_video.jobs import invalidate_all_audio, invalidate_avatar_products
    from src.db.models.premium_video import PremiumVideoJob

    jobs = session.query(PremiumVideoJob).filter_by(profile_id=profile_id).all()
    for job in jobs:
        if _finished_remake(job):
            continue
        if voice:
            invalidate_all_audio(job)
            if job.stage != "plan":
                job.stage = "narration"
        elif avatar:
            invalidate_avatar_products(job)


def delete_profile(session: Session, profile_id: str) -> None:
    """Remove one host, its audition files, and any work still pointing at it."""
    import json
    import shutil

    from src.db.models.premium_video import PremiumVideoJob
    from src.utils.paths import get_data_dir

    profile = session.get(PresenterProfile, profile_id)
    if profile is None:
        raise ValueError("方案不存在")
    jobs = session.query(PremiumVideoJob).filter_by(profile_id=profile_id).all()
    from services.premium_video.jobs import invalidate_all_audio, update_plan

    for job in jobs:
        if _finished_remake(job):
            continue
        job.profile_id = None
        try:
            plan = json.loads(job.plan_json or "{}")
        except json.JSONDecodeError:
            plan = {}
        if isinstance(plan, dict) and plan.get("profile_id") == profile_id:
            plan["profile_id"] = ""
            update_plan(job, plan)
        else:
            invalidate_all_audio(job)
            if job.stage != "plan":
                job.stage = "narration"
        session.add(job)
    session.delete(profile)
    session.flush()
    folder = get_data_dir() / "digital_human" / "profiles" / profile_id
    if folder.is_dir():
        shutil.rmtree(folder)


def list_selectable_profiles(session: Session) -> list[PresenterProfile]:
    return (
        session.query(PresenterProfile)
        .filter(PresenterProfile.test_status == "passed")
        .all()
    )


TEST_SENTENCE = "今天用一句话，试听这个主播的声音和口型。"
VOICE_TEST_SENTENCE = "今天用一句话，试听这个主播的声音。"


def resolve_test_engine(profile: PresenterProfile) -> str:
    if is_voice_only(profile):
        return "voice"
    if profile.engine == "auto":
        return "echomimic" if profile.avatar_kind == "image" else "musetalk"
    return profile.engine


def production_audition():
    """Real voice and lip-sync for one audition sentence. Tests replace this."""
    import shutil
    from pathlib import Path

    from services.premium_video.avatar import production_run_ai
    from services.premium_video.narration import production_backends
    from src.utils.paths import get_data_dir, resolve_local_asset_path, to_data_url_path

    backends = production_backends()

    def _keep(profile_id: str, source: str, filename: str) -> str:
        src = resolve_local_asset_path(source) or Path(source)
        if not src.is_file():
            raise RuntimeError("试听结果文件不存在")
        dest = get_data_dir() / "digital_human" / "profiles" / profile_id / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return to_data_url_path(dest)

    def synthesize(profile: PresenterProfile, text: str) -> str:
        if profile.voice_kind == "clone":
            spoken = backends["clone_tts"](text, profile.reference_audio_path)
        else:
            spoken = backends["preset_tts"](text, profile.preset_voice_id or PRESET_VOICES[0])
        audio = spoken.get("audio_path") or ""
        suffix = Path(audio).suffix or ".mp3"
        return _keep(profile.id, audio, "sample-audio" + suffix)

    def lipsync(profile: PresenterProfile, audio: str) -> str:
        audio_file = resolve_local_asset_path(audio)
        avatar_file = resolve_local_asset_path(profile.avatar_path)
        if audio_file is None:
            raise RuntimeError("试听声音文件不存在")
        if avatar_file is None:
            raise RuntimeError("形象文件不存在")
        raw = production_run_ai(
            engine=profile.resolved_engine or profile.engine,
            avatar=str(avatar_file),
            audio=str(audio_file),
            batch_size=profile.batch_size or 4,
            use_super_resolution=bool(profile.use_super_resolution),
        )
        return _keep(profile.id, raw, "sample.mp4")

    return synthesize, lipsync


def run_profile_test(session: Session, profile_id: str, *, synthesize, lipsync) -> PresenterProfile:
    profile = session.get(PresenterProfile, profile_id)
    if profile is None:
        raise ValueError("方案不存在")
    profile.test_status = "testing"
    profile.resolved_engine = resolve_test_engine(profile)
    try:
        sentence = VOICE_TEST_SENTENCE if is_voice_only(profile) else TEST_SENTENCE
        audio = synthesize(profile, sentence)
        video = "" if is_voice_only(profile) else lipsync(profile, audio)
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
