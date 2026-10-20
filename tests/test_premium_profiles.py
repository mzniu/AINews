import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.engine import Base
import src.db.models.premium_video  # noqa: F401


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()


def test_wav2lip_rejects_image(session):
    from services.premium_video.profiles import save_profile

    with pytest.raises(ValueError, match="wav2lip"):
        save_profile(session, {
            "name": "甲",
            "avatar_kind": "image",
            "avatar_path": "/data/a.png",
            "voice_kind": "preset",
            "preset_voice_id": "zh-CN-YunyangNeural",
            "engine": "wav2lip",
        })


def test_clone_and_preset_save_untested(session):
    from services.premium_video.profiles import list_selectable_profiles, save_profile

    save_profile(session, {
        "name": "克隆",
        "avatar_kind": "video",
        "avatar_path": "/data/a.mp4",
        "voice_kind": "clone",
        "reference_audio_path": "/data/ref.wav",
        "engine": "musetalk",
    })
    save_profile(session, {
        "name": "预置",
        "avatar_kind": "image",
        "avatar_path": "/data/a.png",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-XiaoxiaoNeural",
        "engine": "echomimic",
    })
    assert list_selectable_profiles(session) == []


def test_failed_profile_stays_unselectable(session):
    from services.premium_video.profiles import list_selectable_profiles, run_profile_test, save_profile

    profile = save_profile(session, {
        "name": "甲",
        "avatar_kind": "video",
        "avatar_path": "/data/a.mp4",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "auto",
    })

    def synthesize(_profile, _text):
        return "/tmp/sample.wav"

    def lipsync(_profile, _audio):
        raise RuntimeError("engine down")

    run_profile_test(session, profile.id, synthesize=synthesize, lipsync=lipsync)
    session.refresh(profile)
    assert profile.test_status == "failed"
    assert profile.resolved_engine == ""
    assert list_selectable_profiles(session) == []


def test_auto_video_uses_musetalk_and_passes(session):
    from services.premium_video.profiles import list_selectable_profiles, run_profile_test, save_profile

    profile = save_profile(session, {
        "name": "乙",
        "avatar_kind": "video",
        "avatar_path": "/data/a.mp4",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "auto",
    })
    seen = {}

    def synthesize(_profile, text):
        seen["text"] = text
        return "/tmp/sample.wav"

    def lipsync(prof, _audio):
        seen["engine"] = prof.resolved_engine or prof.engine
        return "/tmp/sample.mp4"

    run_profile_test(session, profile.id, synthesize=synthesize, lipsync=lipsync)
    session.refresh(profile)
    assert seen["engine"] == "musetalk"
    assert seen["text"] == "今天用一句话，试听这个主播的声音和口型。"
    assert profile.test_status == "passed"
    assert profile.resolved_engine == "musetalk"
    assert [row.id for row in list_selectable_profiles(session)] == [profile.id]


def test_auto_image_uses_echomimic(session):
    from services.premium_video.profiles import run_profile_test, save_profile

    profile = save_profile(session, {
        "name": "丙",
        "avatar_kind": "image",
        "avatar_path": "/data/a.png",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "auto",
    })
    seen = {}

    def lipsync(prof, _audio):
        seen["engine"] = prof.resolved_engine
        return "/tmp/sample.mp4"

    run_profile_test(
        session,
        profile.id,
        synthesize=lambda *_a: "/tmp/sample.wav",
        lipsync=lipsync,
    )
    assert seen["engine"] == "echomimic"

