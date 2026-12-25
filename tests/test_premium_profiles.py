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


def test_audition_route_uses_the_injected_backends():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool

    from api.routes.digital_human_routes import get_profile_db, router

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override():
        db = factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_profile_db] = override

    def fake_audition():
        return (lambda _profile, _text: "data/sample.wav", lambda _profile, _audio: "data/sample.mp4")

    import services.premium_video.profiles as profiles
    original = profiles.production_audition
    profiles.production_audition = fake_audition
    try:
        client = TestClient(app)
        created = client.post("/api/digital-human/profiles", json={
            "name": "主播",
            "avatar_kind": "video",
            "avatar_path": "/data/a.mp4",
            "voice_kind": "preset",
            "preset_voice_id": "zh-CN-YunyangNeural",
            "engine": "auto",
        })
        assert created.status_code == 200
        tested = client.post(f"/api/digital-human/profiles/{created.json()['profile']['id']}/test")
        assert tested.status_code == 200
        assert tested.json()["profile"]["test_status"] == "passed"
        assert tested.json()["profile"]["sample_video_path"] == "data/sample.mp4"
    finally:
        profiles.production_audition = original


def _voice_payload(name):
    return {
        "name": name,
        "avatar_kind": "none",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "voice",
        "mode": "ai",
        "batch_size": 4,
    }


def test_rename_keeps_a_passed_audition(session):
    from services.premium_video.profiles import save_profile, update_profile

    profile = save_profile(session, _voice_payload("旧名字"))
    profile.test_status = "passed"
    profile.sample_audio_path = "/data/sample.mp3"
    session.flush()
    updated = update_profile(session, profile.id, _voice_payload("新名字"))
    assert updated.name == "新名字"
    assert updated.test_status == "passed"
    assert updated.sample_audio_path == "/data/sample.mp3"


def test_voice_change_clears_the_audition(session):
    from services.premium_video.profiles import save_profile, update_profile

    profile = save_profile(session, _voice_payload("甲"))
    profile.test_status = "passed"
    profile.sample_audio_path = "/data/sample.mp3"
    session.flush()
    payload = _voice_payload("甲")
    payload["preset_voice_id"] = "zh-CN-XiaoxiaoNeural"
    updated = update_profile(session, profile.id, payload)
    assert updated.test_status == "untested"
    assert updated.sample_audio_path == ""
    assert updated.preset_voice_id == "zh-CN-XiaoxiaoNeural"


def test_profile_voice_change_invalidates_job_audio_and_downstream(session):
    import json

    from services.premium_video.jobs import plan_signature
    from services.premium_video.profiles import save_profile, update_profile
    from src.db.models.premium_video import PremiumVideoJob

    payload = _voice_payload("声音")
    profile = save_profile(session, payload)
    plan = {
        "profile_id": profile.id,
        "lines": [{"id": "l1", "text": "测试口播", "on_camera": False}],
    }
    job = PremiumVideoJob(
        id="profile-voice-job",
        entry_article_id="0" * 32,
        profile_id=profile.id,
        plan_json=json.dumps(plan),
        timeline_json=json.dumps({
            "plan_sig": plan_signature(plan),
            "lines": [{"id": "l1", "audio_path": "/voice.mp3", "avatar_path": "/avatar.mp4"}],
        }),
        video_path="/finished.mp4",
        qa_json='{"ok":true}',
        stage="render",
        status="ready",
    )
    session.add(job)
    session.flush()
    payload["preset_voice_id"] = "zh-CN-XiaoxiaoNeural"

    update_profile(session, profile.id, payload)

    assert job.stage == "narration"
    assert job.status == "active"
    assert job.video_path == ""
    assert job.qa_json == ""
    line = json.loads(job.timeline_json)["lines"][0]
    assert line["audio_path"] == ""
    assert line["avatar_path"] == ""


def test_profile_avatar_change_keeps_audio_and_invalidates_avatar(session):
    import json

    from services.premium_video.profiles import save_profile, update_profile
    from src.db.models.premium_video import PremiumVideoJob

    payload = {
        "name": "主播",
        "avatar_kind": "video",
        "avatar_path": "/old.mp4",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "musetalk",
    }
    profile = save_profile(session, payload)
    job = PremiumVideoJob(
        id="profile-avatar-job",
        entry_article_id="0" * 32,
        profile_id=profile.id,
        plan_json=json.dumps({
            "profile_id": profile.id,
            "lines": [{"id": "l1", "text": "测试口播", "on_camera": True}],
        }),
        timeline_json=json.dumps({
            "lines": [{"id": "l1", "audio_path": "/voice.mp3", "avatar_path": "/avatar.mp4"}],
        }),
        video_path="/finished.mp4",
        qa_json='{"ok":true}',
        stage="render",
        status="ready",
    )
    session.add(job)
    session.flush()
    payload["avatar_path"] = "/new.mp4"

    update_profile(session, profile.id, payload)

    assert job.stage == "avatar"
    assert job.status == "active"
    assert job.video_path == ""
    assert job.qa_json == ""
    line = json.loads(job.timeline_json)["lines"][0]
    assert line["audio_path"] == "/voice.mp3"
    assert line["avatar_path"] == ""


def test_delete_profile_removes_the_host_and_its_audition(session, tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    from services.premium_video.profiles import delete_profile, save_profile
    from src.db.models.premium_video import PremiumVideoJob

    profile = save_profile(session, _voice_payload("待删"))
    job = PremiumVideoJob(
        id="job-del",
        entry_article_id="0" * 32,
        plan_json=json.dumps({"profile_id": profile.id, "lines": []}),
        profile_id=profile.id,
        materials_json="{}",
        timeline_json="{}",
        video_path="",
        qa_json="{}",
        error="",
    )
    session.add(job)
    folder = tmp_path / "data" / "digital_human" / "profiles" / profile.id
    folder.mkdir(parents=True)
    (folder / "sample.mp4").write_bytes(b"mp4")
    session.flush()
    delete_profile(session, profile.id)
    assert session.get(type(profile), profile.id) is None
    assert job.profile_id is None
    assert json.loads(job.plan_json)["profile_id"] == ""
    assert not folder.exists()


def test_voice_only_profile_passes_without_lipsync(session):
    from services.premium_video.profiles import list_selectable_profiles, run_profile_test, save_profile

    profile = save_profile(session, {
        "name": "只配音",
        "avatar_kind": "none",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-XiaoxiaoNeural",
        "engine": "voice",
    })
    seen = {}

    def synthesize(_profile, text):
        seen["text"] = text
        return "/tmp/voice.mp3"

    def lipsync(_profile, _audio):
        raise AssertionError("只配音不应做口型")

    run_profile_test(session, profile.id, synthesize=synthesize, lipsync=lipsync)
    session.refresh(profile)
    assert seen["text"] == "今天用一句话，试听这个主播的声音。"
    assert profile.test_status == "passed"
    assert profile.resolved_engine == "voice"
    assert profile.sample_video_path == ""
    assert profile.avatar_path == ""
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

