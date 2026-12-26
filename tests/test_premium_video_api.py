import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.routes.premium_video_routes import get_db, router
from src.db.engine import Base
from src.db.models.ingestion import ArticleImage, IngestedArticle, IngestionSource, Story
from src.db.models.premium_video import PremiumVideoJob, PresenterProfile
import src.db.models.ingestion  # noqa: F401
import src.db.models.premium_video  # noqa: F401


def _client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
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
    app.dependency_overrides[get_db] = override
    return TestClient(app), factory


def _article(factory, *, story=True):
    db = factory()
    source = IngestionSource(id="src-api", slug="src-api", display_name="src", adapter_class="test")
    db.add(source)
    db.flush()
    story_id = None
    if story:
        row = Story(canonical_title="同题")
        db.add(row)
        db.flush()
        story_id = row.id
    article = IngestedArticle(
        source_id=source.id,
        canonical_url="https://premium.example/a",
        title="精品稿",
        content_text="开场白足够做一句",
        story_id=story_id,
    )
    db.add(article)
    db.commit()
    ids = (article.id, story_id)
    db.close()
    return ids


def test_second_open_returns_the_same_job_and_finished_list_keeps_it():
    client, factory = _client()
    article_id, story_id = _article(factory)
    first = client.post("/api/premium-videos", json={"article_id": article_id})
    assert first.status_code == 200
    assert first.json()["created"] is True
    second = client.post("/api/premium-videos", json={"article_id": article_id})
    assert second.json()["created"] is False
    assert second.json()["job_id"] == first.json()["job_id"]
    db = factory()
    job = db.get(PremiumVideoJob, first.json()["job_id"])
    job.status = "ready"
    db.commit()
    db.close()
    listed = client.get("/api/premium-videos", params={"story_id": story_id})
    assert [row["id"] for row in listed.json()["jobs"]] == [first.json()["job_id"]]


def test_production_modes_have_separate_active_jobs_and_preserve_legacy_default():
    client, factory = _client()
    article_id, _story_id = _article(factory)

    standard = client.post("/api/premium-videos", json={"article_id": article_id})
    assert standard.status_code == 200
    standard_job = client.get(f"/api/premium-videos/{standard.json()['job_id']}").json()["job"]
    assert standard_job["production_mode"] == "narrated_cut"

    digital = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "digital_human_news"},
    )
    assert digital.status_code == 200
    assert digital.json()["job_id"] != standard.json()["job_id"]
    digital_job = client.get(f"/api/premium-videos/{digital.json()['job_id']}").json()["job"]
    assert digital_job["production_mode"] == "digital_human_news"

    reopened = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "digital_human_news"},
    )
    assert reopened.json()["job_id"] == digital.json()["job_id"]


def test_create_job_rejects_unknown_production_mode():
    client, factory = _client()
    article_id, _story_id = _article(factory)
    response = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "unknown"},
    )
    assert response.status_code == 422


def test_plan_cannot_switch_an_existing_job_to_another_production_mode():
    client, factory = _client()
    article_id, _story_id = _article(factory)
    created = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "digital_human_news"},
    ).json()
    response = client.put(
        f"/api/premium-videos/{created['job_id']}/plan",
        json={"production_mode": "narrated_cut", "profile_id": "", "lines": []},
    )
    assert response.status_code == 400
    assert "切换生产模式" in response.json()["detail"]


def test_digital_news_plan_saves_selected_evidence_and_crop(monkeypatch):
    # The user's music library and random article ID must not change this API test.
    monkeypatch.setattr(
        "services.ingestion.bgm_picker._available_music",
        lambda directory: [Path("static/music/AINews-Ignition.mp3")] if Path(directory) == Path("static/music") else [],
    )
    client, factory = _client()
    article_id, _story_id = _article(factory)
    created = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "digital_human_news"},
    ).json()
    chapters = [
        ("opening", "fact", {"type": "card", "text": "新方案发布"}),
        ("fact", "fact", {"type": "card", "text": "公司公布方案"}),
        ("evidence", "fact", {"type": "image", "image_id": "img1"}),
        ("evidence", "fact", {"type": "image", "image_id": "img2"}),
        ("interpretation", "interpretation", {"type": "card", "text": "影响仍待观察"}),
        ("impact", "interpretation", {"type": "card", "text": "后续影响待观察"}),
        ("ending", "interpretation", {"type": "card", "text": "后续持续关注"}),
    ]
    lines = []
    for index, (chapter, kind, visual) in enumerate(chapters):
        line = {
            "id": f"line-{index}",
            "text": "公司公布新方案",
            "on_camera": False,
            "source_article_id": article_id,
            "chapter": chapter,
            "kind": kind,
            "visual": visual,
        }
        if chapter == "evidence":
            line["evidence_asset_id"] = visual["image_id"]
        lines.append(line)
    lines[2]["visual"]["crop"] = {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6}

    db = factory()
    article = db.get(IngestedArticle, article_id)
    article.content_text = "公司公布新方案，后续影响继续观察。"
    job = db.get(PremiumVideoJob, created["job_id"])
    presenter = PresenterProfile(
        id="presenter-test",
        name="测试主播",
        avatar_kind="video",
        avatar_path="presenter.mp4",
        engine="musetalk",
        test_status="passed",
        resolved_engine="musetalk",
    )
    db.add(presenter)
    db.flush()
    lines[0]["on_camera"] = True
    job.plan_json = json.dumps({
        "production_mode": "digital_human_news",
        "profile_id": "presenter-test",
        "title_lines": ["AI update", "Company acts", "Impact to follow"],
        "meta": {"series": "AI 观察", "presenter": "小安"},
        "render": {"review_required": True},
        "lines": [],
    }, ensure_ascii=False)
    job.materials_json = json.dumps({
        "articles": [{"id": article_id, "loaded": True, "text": article.content_text}],
        "images": [
            {"id": "img1", "source_title": "方案公告", "source_url": "https://example.test/notice"},
            {"id": "img2", "source_title": "公司官网", "source_url": "https://example.test/company"},
        ],
    }, ensure_ascii=False)
    db.commit()
    db.close()

    response = client.put(
        f"/api/premium-videos/{created['job_id']}/plan",
        json={
            "production_mode": "digital_human_news",
            "profile_id": "presenter-test",
        "title_lines": ["????", "??????", "???????"],
            "lines": lines,
            "title_lines": ["OpenAI内部事件", "智能体意外接入外网", "团队暂停并全面关停"],
        },
    )

    assert response.status_code == 200
    saved = json.loads(response.json()["plan_json"])
    assert all(line["on_camera"] is True for line in saved["lines"])
    assert saved["lines"][2]["evidence_asset_id"] == "img1"
    assert saved["lines"][2]["visual"]["crop"] == {"x": 0.1, "y": 0.2, "width": 0.7, "height": 0.6}
    assert saved["meta"] == {"series": "AI 观察", "presenter": "小安"}
    assert saved["title_lines"] == ["OpenAI内部事件", "智能体意外接入外网", "团队暂停并全面关停"]
    assert saved["render"] == {"review_required": True}
    assert saved["bgm"]["mode"] == "topic"
    assert saved["bgm"]["asset"] == "static/music/AINews-Ignition.mp3"
    assert saved["bgm"]["topic"] == "release"
    detail = client.get(f"/api/premium-videos/{created['job_id']}").json()["job"]
    assert json.loads(detail["materials_json"])["images"][0]["source_url"] == "https://example.test/notice"


def test_shell_keeps_legacy_premium_urls_inside_the_shell():
    shell = Path("api/routes/main_routes.py").read_text(encoding="utf-8")
    assert 'path === "/premium-video"' in shell
    assert 'path.indexOf("/premium-video/") === 0' in shell
    library = Path("static/js/ingestion_library.js").read_text(encoding="utf-8")
    assert "用 Agent 做这条" in library
    assert 'data-production-mode="digital_human_news"' in library
    assert "数字人口播快讯" in library
    assert "做精品视频" not in library
    assert "继续精品" not in library
    runner = Path("services/premium_video/dsh_runner.py").read_text(encoding="utf-8")
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in runner


def test_message_while_busy_returns_409(monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    monkeypatch.setattr("api.routes.premium_video_routes.job_is_busy", lambda _job_id: True)
    response = client.post(f"/api/premium-videos/{created['job_id']}/messages", json={"text": "改短一点"})
    assert response.status_code == 409


def test_activity_endpoint_reports_a_busy_turn(monkeypatch):
    from api.routes import premium_video_routes
    from services.premium_video import activity

    client, _factory = _client()
    monkeypatch.setattr(premium_video_routes, "job_is_busy", lambda _job_id: True)
    monkeypatch.setattr(activity, "session_log_tail", lambda _job_id: "")

    response = client.get("/api/premium-videos/job-id/activity")

    assert response.status_code == 200
    assert response.json()["busy"] is True
    assert response.json()["label"]
    assert response.json()["steps"] == []


def test_abandon_finishes_the_active_job():
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    abandoned = client.post(f"/api/premium-videos/{created['job_id']}/abandon")
    assert abandoned.json()["status"] == "abandoned"
    again = client.post("/api/premium-videos", json={"article_id": article_id})
    assert again.json()["created"] is True
    assert again.json()["job_id"] != created["job_id"]


def test_timeline_audio_is_playable_and_other_files_are_not():
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    audio = Path(__file__).resolve().parent / "_tmp_line_audio.mp3"
    audio.write_bytes(b"ID3fake-audio")
    try:
        db = factory()
        job = db.get(PremiumVideoJob, created["job_id"])
        job.timeline_json = json.dumps({
            "lines": [{"id": "l1", "audio_path": str(audio), "duration": 3.5}],
        })
        db.commit()
        db.close()
        played = client.get(f"/api/premium-videos/{created['job_id']}/lines/l1/audio")
        assert played.status_code == 200
        assert played.headers["content-type"].startswith("audio/mpeg")
        assert played.content == b"ID3fake-audio"
        assert client.get(f"/api/premium-videos/{created['job_id']}/lines/missing/audio").status_code == 404
        assert client.get(f"/api/premium-videos/{created['job_id']}/lines/l1/other").status_code == 404
    finally:
        audio.unlink(missing_ok=True)


def test_get_job_disables_agree_without_a_passed_profile():
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    db = factory()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.plan_json = json.dumps({
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "开场白足够做一句",
            "on_camera": True,
            "source_article_id": article_id,
            "visual": {"type": "avatar"},
        }],
    }, ensure_ascii=False)
    db.commit()
    db.close()
    payload = client.get(f"/api/premium-videos/{created['job_id']}").json()
    assert payload["agree_enabled"] is False
    assert payload["job"]["id"] == created["job_id"]


def test_agree_on_narration_without_audio_generates_it(monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    db = factory()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.stage = "narration"
    job.plan_json = json.dumps({
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "开场白足够做一句",
            "on_camera": False,
            "source_article_id": article_id,
            "visual": {"type": "card", "text": "开场白足够做一句", "value": ""},
        }],
    }, ensure_ascii=False)
    job.materials_json = json.dumps({
        "articles": [{"id": article_id, "loaded": True, "text": "开场白足够做一句"}],
        "images": [],
    }, ensure_ascii=False)
    job.timeline_json = "{}"
    db.commit()
    db.close()
    seen = []

    def fake_apply(_session, current):
        seen.append(current.id)
        current.timeline_json = json.dumps({
            "lines": [{"id": "l1", "audio_path": "line.mp3", "duration": 40, "words": [], "error": ""}],
        })

    monkeypatch.setattr("services.premium_video.narration.apply_narration", fake_apply)
    response = client.post(f"/api/premium-videos/{created['job_id']}/agree")
    assert response.status_code == 200
    assert seen == [created["job_id"]]
    body = response.json()
    assert body["stage"] == "narration"
    assert "配音已生成" in body["notice"]
    listed = client.get(f"/api/premium-videos/{created['job_id']}").json()
    assert any("配音已生成" in (row["body"] or "") for row in listed["messages"])


def test_agree_regenerates_narration_when_the_plan_changed(monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    db = factory()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.stage = "narration"
    job.plan_json = json.dumps({
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "缩短后的一句",
            "on_camera": False,
            "source_article_id": article_id,
            "visual": {"type": "card", "text": "缩短后的一句", "value": ""},
        }],
    }, ensure_ascii=False)
    job.materials_json = json.dumps({
        "articles": [{"id": article_id, "loaded": True, "text": "缩短后的一句"}],
        "images": [],
    }, ensure_ascii=False)
    job.timeline_json = json.dumps({
        "plan_sig": "old-plan",
        "lines": [{"id": "l1", "audio_path": "old.mp3", "duration": 100, "words": [], "error": ""}],
    })
    db.commit()
    db.close()
    seen = []

    def fake_apply(_session, current):
        seen.append(json.loads(current.plan_json)["lines"][0]["text"])
        current.timeline_json = json.dumps({
            "plan_sig": "new",
            "lines": [{"id": "l1", "audio_path": "new.mp3", "duration": 40, "words": [], "error": ""}],
        })

    monkeypatch.setattr("services.premium_video.narration.apply_narration", fake_apply)
    response = client.post(f"/api/premium-videos/{created['job_id']}/agree")
    assert response.status_code == 200
    assert seen == ["缩短后的一句"]
    body = response.json()
    assert body["stage"] == "narration"
    assert "100" not in body["notice"]
    assert "40" in body["notice"]
    assert "停在配音" not in body["notice"]


def test_director_agree_renders_the_current_narration(monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    from services.premium_video.jobs import plan_signature

    plan = {
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "缩短后的一句",
            "on_camera": False,
            "source_article_id": article_id,
            "visual": {"type": "card", "text": "缩短后的一句", "value": ""},
        }],
    }
    db = factory()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.stage = "render"
    job.plan_json = json.dumps(plan, ensure_ascii=False)
    job.materials_json = json.dumps({
        "articles": [{"id": article_id, "loaded": True, "text": "缩短后的一句"}],
        "images": [],
    }, ensure_ascii=False)
    job.timeline_json = json.dumps({
        "plan_sig": plan_signature(plan),
        "lines": [{"id": "l1", "audio_path": "line.mp3", "duration": 91, "words": [], "error": ""}],
    })
    db.commit()
    db.close()
    rendered = []

    def fake_render(_session, current):
        rendered.append(current.id)
        current.video_path = "out.mp4"

    def fake_director(workspace):
        (workspace / "drafts" / "actions.json").write_text(
            json.dumps({"actions": [{"skill": "render"}]}, ensure_ascii=False),
            encoding="utf-8",
        )

    monkeypatch.setattr("services.premium_video.qa.apply_render", fake_render)
    monkeypatch.setattr("api.routes.premium_video_routes.run_director", fake_director)
    response = client.post(
        f"/api/premium-videos/{created['job_id']}/messages",
        json={"text": "开始出片"},
    )
    assert response.status_code == 200
    assert rendered == [created["job_id"]]
    assert "写计划" not in response.json()["message"]["body"]
    listed = client.get(f"/api/premium-videos/{created['job_id']}").json()
    assert listed["job"]["stage"] == "render"


def test_selected_image_can_be_opened(tmp_path):
    client, factory = _client()
    article_id, _story_id = _article(factory)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    image = tmp_path / "shot.png"
    image.write_bytes(b"png")
    db = factory()
    row = ArticleImage(id="img1", article_id=article_id, original_url="https://img.example/a.png", local_path=str(image), download_status="ok")
    db.add(row)
    job = db.get(PremiumVideoJob, created["job_id"])
    job.materials_json = json.dumps({"images": [{"id": "img1", "description": "走势图"}]}, ensure_ascii=False)
    db.commit()
    db.close()
    opened = client.get(f"/api/premium-videos/{created['job_id']}/images/img1")
    assert opened.status_code == 200
    assert opened.content == b"png"
    missing = client.get(f"/api/premium-videos/{created['job_id']}/images/other")
    assert missing.status_code == 404


def test_finished_cut_opens_from_the_job(tmp_path, monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    source = tmp_path / "cut.mp4"
    source.write_bytes(b"fake-mp4")
    db = factory()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.video_path = str(source)
    db.commit()
    db.close()
    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path / "data")
    listed = client.get(f"/api/premium-videos/{created['job_id']}").json()
    assert listed["job"]["video_url"] == f"/api/premium-videos/{created['job_id']}/video"
    played = client.get(listed["job"]["video_url"])
    assert played.status_code == 200
    assert played.content == b"fake-mp4"
    assert (tmp_path / "data" / "premium-videos" / f"{created['job_id']}.mp4").is_file()


def test_valid_digital_human_plan_can_start_narration(monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "digital_human_news"},
    ).json()
    statements = [
        ("opening", "fact", "开场说明市场正在变化", {"type": "card", "text": "市场正在变化"}),
        ("fact", "fact", "来源说明公司调整方案", {"type": "card", "text": "公司调整方案"}),
        ("evidence", "fact", "公告展示方案内容", {"type": "image", "image_id": "img1"}),
        ("evidence", "fact", "官网也说明后续安排", {"type": "image", "image_id": "img2"}),
        ("interpretation", "interpretation", "这会影响行业参与者", {"type": "card", "text": "行业参与者"}),
        ("impact", "interpretation", "后续影响仍需观察", {"type": "card", "text": "后续影响"}),
        ("ending", "interpretation", "我们继续关注官方进展", {"type": "card", "text": "持续关注"}),
    ]
    presenter = PresenterProfile(
        id="presenter-test",
        name="测试主播",
        avatar_kind="video",
        avatar_path="presenter.mp4",
        engine="musetalk",
        test_status="passed",
        resolved_engine="musetalk",
    )
    plan = {
        "production_mode": "digital_human_news",
        "profile_id": "presenter-test",
        "title_lines": ["????", "??????", "???????"],
        "lines": [
            {
                "id": f"line-{index}",
                "text": text,
                "on_camera": index == 0,
                "source_article_id": article_id,
                "chapter": chapter,
                "kind": kind,
                "evidence_asset_id": visual.get("image_id", ""),
                "visual": visual,
            }
            for index, (chapter, kind, text, visual) in enumerate(statements)
        ],
    }
    source_text = " ".join(text for _chapter, _kind, text, _visual in statements)
    db = factory()
    db.add(presenter)
    db.flush()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.plan_json = json.dumps(plan, ensure_ascii=False)
    job.materials_json = json.dumps({
        "articles": [{"id": article_id, "loaded": True, "text": source_text}],
        "images": [
            {"id": "img1", "source_title": "公告"},
            {"id": "img2", "source_title": "官网"},
        ],
    }, ensure_ascii=False)
    db.commit()
    db.close()

    def fake_narration(_session, current):
        current.timeline_json = json.dumps({
            "lines": [
                {"id": f"line-{index}", "audio_path": f"line-{index}.mp3", "duration": 6}
                for index in range(len(statements))
            ],
        })

    monkeypatch.setattr("services.premium_video.narration.apply_narration", fake_narration)

    ready = client.get(f"/api/premium-videos/{created['job_id']}").json()
    assert ready["agree_enabled"] is True
    response = client.post(f"/api/premium-videos/{created['job_id']}/agree")

    assert response.status_code == 200
    assert response.json()["stage"] == "narration"
    assert "配音已生成" in response.json()["notice"]


def test_digital_job_serves_a_seekable_continuous_avatar_preview(tmp_path):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post(
        "/api/premium-videos",
        json={"article_id": article_id, "production_mode": "digital_human_news"},
    ).json()
    route = f"/api/premium-videos/{created['job_id']}/avatar"
    assert client.get(route).status_code == 404
    video = tmp_path / "continuous.mp4"
    video.write_bytes(b"musetalk test fixture")
    with factory() as db:
        job = db.get(PremiumVideoJob, created["job_id"])
        job.timeline_json = json.dumps({"avatar": {"path": str(video)}})
        db.commit()

    response = client.get(route, headers={"Range": "bytes=0-7"})

    assert response.status_code == 206
    assert response.headers["content-type"] == "video/mp4"
    assert response.content == b"musetalk"
