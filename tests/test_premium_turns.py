import json
import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.turns import handle_text
from src.db.engine import Base
from src.db.models.premium_video import PremiumVideoJob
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


def _job(session, *, plan=None, materials=None) -> PremiumVideoJob:
    job = PremiumVideoJob(
        entry_article_id="art-entry",
        stage="plan",
        status="active",
        plan_json=json.dumps(plan or {}, ensure_ascii=False),
        materials_json=json.dumps(materials or {}, ensure_ascii=False),
    )
    session.add(job)
    session.flush()
    return job


def _line(text, source="a1"):
    return {
        "id": "l1" if text != "第二句原文" else "l2",
        "text": text,
        "on_camera": False,
        "source_article_id": source,
        "visual": {"type": "card", "text": text, "value": ""},
    }


def test_open_article_phrase_does_not_call_runner(session):
    called = []
    job = _job(session, materials={
        "entry_article_id": "art-entry",
        "primary_article_id": "art-entry",
        "articles": [
            {
                "id": "art-entry",
                "loaded": True,
                "text": "入口正文",
                "raw_text": "入口正文",
                "similarity": 1,
                "open_error": "",
            },
            {
                "id": "art-9",
                "loaded": False,
                "text": "",
                "raw_text": "第九篇正文",
                "similarity": 0.2,
                "open_error": "",
            },
        ],
        "images": [],
        "related": [],
    })
    handle_text(session, job, "打开文章 art-9", runner=lambda _ws: called.append(1))
    assert called == []
    assert "art-9" in job.materials_json
    loaded = next(row for row in json.loads(job.materials_json)["articles"] if row["id"] == "art-9")
    assert loaded["loaded"] is True


def test_path_escape_discards_plan(session):
    original = "第二句原文"
    plan = {
        "profile_id": "",
        "lines": [
            _line("第一句"),
            _line(original),
        ],
    }
    job = _job(session, plan=plan, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "第一句第二句原文"}],
        "images": [],
    })
    outside = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "cmd.exe"
    escaped = {
        "profile_id": "",
        "lines": [_line("第一句"), {**_line(original), "text": "改短了"}],
    }

    def runner(workspace: Path):
        (workspace / "drafts").mkdir(parents=True, exist_ok=True)
        (workspace / "drafts" / "plan.json").write_text(json.dumps(escaped, ensure_ascii=False), encoding="utf-8")
        (workspace / "session.jsonl").write_text(
            json.dumps({"type": "tool/call", "arguments": {"path": str(outside)}}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    handle_text(session, job, "把第二句改短", runner=runner)
    assert json.loads(job.plan_json)["lines"][1]["text"] == original


def test_excluding_related_rejects_numbers_only_found_there(session):
    plan = {"profile_id": "", "lines": [_line("没有数字")]}
    job = _job(session, plan=plan, materials={
        "articles": [{"id": "a1", "loaded": True, "text": "没有数字"}],
        "images": [],
        "related": [{"story_id": "s2", "loaded": True, "text": "订单储备约500亿美元", "title": "相关"}],
        "related_excluded": False,
    })
    handle_text(session, job, "不要用相关主题", runner=lambda _ws: (_ for _ in ()).throw(AssertionError("runner")))
    bad = {"profile_id": "", "lines": [_line("储备500亿美元")]}

    def runner(workspace: Path):
        (workspace / "drafts").mkdir(parents=True, exist_ok=True)
        (workspace / "drafts" / "plan.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")

    message = handle_text(session, job, "写上相关稿里的数字", runner=runner)
    assert json.loads(job.plan_json)["lines"][0]["text"] == "没有数字"
    assert "500" in message.body


def test_literal_agree_does_not_call_runner(session):
    called = []
    text = "开场白足够做一句"
    job = _job(session, plan={"profile_id": "", "lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    handle_text(session, job, "同意", runner=lambda _ws: called.append(1))
    assert called == []
    assert job.stage == "narration"


def test_prompt_source_has_no_render_commands():
    source = Path("services/premium_video/turns.py").read_text(encoding="utf-8")
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in source
