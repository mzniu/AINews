"""The premium agent can choose a playbook without rewriting the article draft."""
from __future__ import annotations

import json
from pathlib import Path

from src.db.models.ingestion import IngestedArticle, IngestionSource
from src.db.models.playbook import CopyAgentJob, PatternCard, PlaybookVersion
from src.db.models.premium_video import PremiumVideoJob


def _session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import src.db.models.knowledge_graph  # noqa: F401
    import src.db.models.playbook  # noqa: F401
    import src.db.models.premium_video  # noqa: F401
    from src.db.engine import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _article(session, draft='{"summary":"旧文案"}'):
    session.add(IngestionSource(
        id="src",
        slug="src",
        display_name="来源",
        adapter_class="manual",
    ))
    session.flush()
    article = IngestedArticle(
        id="a" * 32,
        source_id="src",
        canonical_url="https://example.test/a",
        title="训练被打断",
        content_text="田柯宇的训练被打断。",
        video_draft_json=draft,
    )
    session.add(article)
    session.flush()
    return article


def _job(session, article):
    job = PremiumVideoJob(
        id="job1",
        entry_article_id=article.id,
        stage="plan",
        status="active",
        plan_json="{}",
        materials_json=json.dumps({
            "articles": [{"id": article.id, "title": article.title, "loaded": True, "text": article.content_text}],
        }, ensure_ascii=False),
        timeline_json="{}",
        video_path="",
        qa_json="{}",
        error="",
        mode="execute",
    )
    session.add(job)
    session.commit()
    return job


def test_named_playbook_is_stored_and_the_article_draft_stays():
    session = _session()
    article = _article(session)
    job = _job(session, article)
    session.add(PlaybookVersion(id="v1", body="对照放前三秒", status="published", trap_passed=True))
    session.commit()
    from services.premium_video.playbook_choice import select_playbook

    result = select_playbook(session, job, {"name": "v1"})
    session.commit()
    plan = json.loads(job.plan_json)
    assert result["ok"] is True
    assert plan["playbook"]["version_id"] == "v1"
    assert "对照放前三秒" in result["playbook"]["body"]
    assert "口播按这个写" in result["note"]
    assert session.get(IngestedArticle, article.id).video_draft_json == '{"summary":"旧文案"}'
    session.close()


def test_empty_library_continues_without_a_playbook():
    session = _session()
    article = _article(session)
    job = _job(session, article)
    from services.premium_video.playbook_choice import select_playbook

    result = select_playbook(session, job, {}, complete_rank=lambda _messages: "{}")
    assert result["ok"] is True
    assert result["note"] == "这次没有打法，按文章写口播。"
    assert "playbook" not in json.loads(job.plan_json)
    session.close()


def test_ranking_picks_the_matching_playbook():
    session = _session()
    article = _article(session)
    job = _job(session, article)
    session.add(PlaybookVersion(id="v_rank", body="推荐打法正文", status="published", trap_passed=True))
    session.add(PlaybookVersion(id="v_cur", body="当前打法正文", status="published", trap_passed=True))
    session.add(CopyAgentJob(
        id="curate1",
        kind="curate",
        status="candidate",
        result_json=json.dumps({"playbook_version_id": "v_rank"}),
    ))
    card = {
        "pattern": {"name": "测试模式", "genre": "short_news_commentary", "purpose": "测"},
        "moves": [{"id": "hook", "function": "钩"}],
        "hook": {"archetype": "curiosity_gap"},
        "motives": {"primary": "emotional_arousal"},
        "verdict": {"kind": "opinion", "function": "controversy_commentary"},
        "evidence_excerpt": "锚",
    }
    session.add(PatternCard(
        source_job_id="curate1",
        card_json=json.dumps(card, ensure_ascii=False),
        verdict_kind="opinion",
        verdict_function="controversy_commentary",
    ))
    from services.copy_agent.pattern_library import cluster_key_for
    from services.copy_agent.settings_store import get_settings
    from services.premium_video.playbook_choice import select_playbook

    settings = get_settings(session)
    settings.current_playbook_version_id = "v_cur"
    session.commit()
    key = cluster_key_for("short_news_commentary", "测试模式")

    def complete_rank(_messages):
        return json.dumps({
            "chosen_cluster_key": key,
            "confidence": "high",
            "ranked": [{"cluster_key": key, "score": 0.9, "reason": "题材贴合"}],
        }, ensure_ascii=False)

    result = select_playbook(session, job, {}, complete_rank=complete_rank)
    plan = json.loads(job.plan_json)
    assert result["ok"] is True
    assert plan["playbook"]["version_id"] == "v_rank"
    assert plan["playbook"]["name"] == "测试模式"
    assert plan["playbook"]["fallback"] is False
    assert session.get(IngestedArticle, article.id).video_draft_json == '{"summary":"旧文案"}'
    session.close()


def test_a_later_plan_keeps_the_chosen_playbook(tmp_path):
    session = _session()
    article = _article(session)
    job = _job(session, article)
    chosen = {
        "version_id": "v1",
        "name": "测试模式",
        "reason": "题材贴合",
        "confidence": "high",
        "fallback": False,
    }
    previous = {
        "playbook": chosen,
        "lines": [{
            "id": "l1",
            "text": "一句口播",
            "on_camera": False,
            "source_article_id": article.id,
            "visual": {"type": "card", "text": "对照", "value": ""},
        }],
    }
    job.plan_json = json.dumps(previous, ensure_ascii=False)
    job.materials_json = json.dumps({
        "articles": [{"id": article.id, "loaded": True, "text": "一句口播"}],
        "images": [],
    }, ensure_ascii=False)
    session.commit()
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    revised = dict(previous)
    revised.pop("playbook")
    revised["lines"][0] = dict(revised["lines"][0])
    revised["lines"][0]["text"] = "改过的口播"
    (workspace / "drafts" / "plan.json").write_text(json.dumps(revised, ensure_ascii=False), encoding="utf-8")
    from services.premium_video.turns import _accept_plan

    note, _shown, _agreed = _accept_plan(session, job, workspace, json.loads(job.materials_json))
    saved = json.loads(job.plan_json)
    assert note == "计划已更新"
    assert saved["playbook"] == chosen
    assert saved["lines"][0]["text"] == "改过的口播"
    session.close()


def test_director_prompt_asks_for_a_playbook_before_narration():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    assert "select_playbook" in source
    assert "premium_select_playbook" in source
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
