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
