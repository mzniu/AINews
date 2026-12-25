"""DSH native-tool bridge helpers."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.dsh_bridge import (
    active_workspace,
    clear_active_workspace,
    invoke_skill_action,
    register_active_workspace,
    verify_bridge_token,
    write_bridge_meta,
)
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


def test_bridge_token_roundtrip(tmp_path: Path):
    write_bridge_meta(tmp_path, "job-1")
    token = (tmp_path / ".premium-dsh-token").read_text(encoding="utf-8").strip()
    bridge = json.loads((tmp_path / "drafts" / "bridge.json").read_text(encoding="utf-8"))
    assert bridge["job_id"] == "job-1"
    assert bridge["token"] == token
    assert str(tmp_path.resolve()) in bridge["roots"]
    assert verify_bridge_token(tmp_path, token)
    assert not verify_bridge_token(tmp_path, "wrong")


def test_active_workspace_registry():
    clear_active_workspace("x")
    assert active_workspace("x") is None
    register_active_workspace("x", Path("/tmp/ws"))
    assert active_workspace("x") == Path("/tmp/ws")
    clear_active_workspace("x")


def test_invoke_unknown_skill(session):
    from src.db.models.premium_video import PremiumVideoJob

    job = PremiumVideoJob(entry_article_id="a1", stage="plan", status="active", plan_json="{}", materials_json="{}")
    session.add(job)
    session.flush()
    register_active_workspace(str(job.id), Path("/tmp"))
    out = invoke_skill_action(session, job, skill="not_a_skill", params={})
    assert out["ok"] is False
