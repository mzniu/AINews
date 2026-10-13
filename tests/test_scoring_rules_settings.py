"""TDD: article scoring rules (signal lists, preview) local overrides."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
import yaml

from services.ingestion.scoring_rules_registry import SIGNAL_LIST_KEYS
from services.ingestion.scoring_rules_settings import (
    get_scoring_rules_settings,
    preview_article_scoring,
    save_scoring_rules_patch,
    validate_scoring_rules_patch,
)


@pytest.fixture(autouse=True)
def _disable_effective_scoring_overlay(monkeypatch):
    monkeypatch.setenv("AINEWS_DISABLE_EFFECTIVE_CONFIG", "1")


@pytest.fixture
def scoring_rules_paths(tmp_path, monkeypatch):
    resource_config = tmp_path / "resources" / "config"
    base_path = resource_config / "article_scoring.yaml"
    writable_local = tmp_path / "appdata" / "config" / "article_scoring.local.yaml"
    resource_config.mkdir(parents=True)
    base_path.write_text(
        yaml.safe_dump(
            {
                "breakthrough_signals": ["首发", "开源"],
                "ai_relevance_keywords": ["AI", "芯片"],
                "penalties": {"marketing_only": -8},
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.scoring_settings.SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.scoring_settings.SCORING_LOCAL_PATH", writable_local)
    monkeypatch.setattr("services.ingestion.scoring_rules_settings.SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.scoring_rules_settings.SCORING_LOCAL_PATH", writable_local)
    return base_path, writable_local


def test_registry_includes_breakthrough_signals():
    keys = {item["key"] for item in SIGNAL_LIST_KEYS}
    assert "breakthrough_signals" in keys
    assert "ai_relevance_keywords" in keys


def test_validate_rejects_empty_signal_token():
    with pytest.raises(ValueError, match="空"):
        validate_scoring_rules_patch({"breakthrough_signals": ["首发", "  "]})



def test_save_patch_writes_only_local_signal_list(scoring_rules_paths):
    _, local_path = scoring_rules_paths
    save_scoring_rules_patch({"breakthrough_signals": ["专利", "首发"]})

    local = yaml.safe_load(local_path.read_text(encoding="utf-8"))
    assert local["breakthrough_signals"] == ["专利", "首发"]
    assert "penalties" not in local


def test_save_patch_preserves_other_local_keys(scoring_rules_paths):
    _, local_path = scoring_rules_paths
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_text(
        yaml.safe_dump({"weights": {"timeliness": 0.2}}, allow_unicode=True),
        encoding="utf-8",
    )
    save_scoring_rules_patch({"ai_relevance_keywords": ["大模型"]})

    local = yaml.safe_load(local_path.read_text(encoding="utf-8"))
    assert local["weights"]["timeliness"] == 0.2
    assert local["ai_relevance_keywords"] == ["大模型"]


def test_get_settings_marks_local_provenance(scoring_rules_paths):
    save_scoring_rules_patch({"breakthrough_signals": ["专利"]})
    view = get_scoring_rules_settings()
    assert view["schema_version"] == 1
    lists = {row["key"]: row for row in view["signal_lists"]}
    assert lists["breakthrough_signals"]["values"] == ["专利"]
    assert lists["breakthrough_signals"]["source"] == "local"
    assert lists["ai_relevance_keywords"]["source"] == "base"


def test_preview_uses_rules_patch_without_persisting(scoring_rules_paths):
    _, local_path = scoring_rules_paths
    result = preview_article_scoring(
        title="高通芯片专利获批",
        summary="测试摘要",
        content_text="",
        rules_patch={"ai_relevance_keywords": ["芯片", "专利", "高通"]},
        published_at=datetime.utcnow() - timedelta(hours=2),
    )
    rel = next(d for d in result["dimensions"] if d["key"] == "relevance")
    assert rel["score"] >= 7
    assert not local_path.exists() or "ai_relevance_keywords" not in yaml.safe_load(
        local_path.read_text(encoding="utf-8") or "{}"
    )


def test_save_rejects_disallowed_top_level_key(scoring_rules_paths):
    with pytest.raises(ValueError, match="not editable"):
        save_scoring_rules_patch({"weights": {"timeliness": 0.99}})
