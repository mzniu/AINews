"""Signal list tuning: merge helper and score lift on real title fixtures."""
from __future__ import annotations

from pathlib import Path

import yaml

from services.ingestion.article_scorer import load_scoring_config, score_article
from services.ingestion.scoring_settings import load_merged_scoring_config
from services.ingestion.scoring_signal_tuning import (
    SIGNAL_LIST_ADDITIONS,
    apply_signal_list_additions,
    merge_signal_lists,
)
from src.utils.config import Config


def test_merge_signal_lists_dedupes_and_preserves_order():
    assert merge_signal_lists(["首发", "突破"], ["突破", "泄露"]) == ["首发", "突破", "泄露"]


def test_apply_additions_includes_data_driven_tokens():
    cfg = apply_signal_list_additions({"event_tension_signals": ["离职"]})
    assert "泄露" in cfg["event_tension_signals"]
    assert cfg["event_tension_signals"][0] == "离职"


def test_event_tension_lift_on_recent_titles():
    base_path = Config.ROOT_DIR / "config" / "article_scoring.yaml"
    base_cfg = load_scoring_config(base_path)
    tuned_cfg = apply_signal_list_additions(yaml.safe_load(base_path.read_text(encoding="utf-8")) or {})

    fixtures = [
        "刚刚，GPT-6代号再泄露，或将周四见",
        "涨价是DeepSeek的原罪？",
        "百度二季度财报：GPU云收入暴增283%，AI业务撑起半壁江山",
    ]
    for title in fixtures:
        before = score_article(title=title, config=base_cfg)
        after = score_article(title=title, config=tuned_cfg)
        et_before = next(d for d in before.dimensions if d.key == "event_tension").score
        et_after = next(d for d in after.dimensions if d.key == "event_tension").score
        assert et_after >= et_before, title
        assert et_after >= 6.0, title

    assert "泄露" in SIGNAL_LIST_ADDITIONS["event_tension_signals"]


def test_load_merged_config_applies_signal_tuning():
    merged = load_merged_scoring_config()
    assert "泄露" in (merged.get("event_tension_signals") or [])
    assert "GPT-6" in (merged.get("hot_products") or [])
