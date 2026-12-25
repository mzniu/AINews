"""Tests for ingestion settings merge."""
import pytest

from services.ingestion.settings import (
    build_local_from_public,
    extract_defaults_for_local,
    load_ingestion_local,
    merge_ingestion_config,
    public_ingestion_settings,
    save_ingestion_local,
)


@pytest.fixture(autouse=True)
def _disable_effective_ingestion_overlay(monkeypatch):
    monkeypatch.setenv("AINEWS_DISABLE_EFFECTIVE_CONFIG", "1")


def test_merge_local_ignores_null_overrides(tmp_path, monkeypatch):
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text(
        """
version: 1
defaults:
  max_list_pages: 2
  stop_after_existing: 5
sources:
  - id: aitnt_travel
    display_name: AITNT
    enabled: true
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)
    local_path.write_text(
        """
version: 1
sources:
  aitnt_travel:
    max_list_pages: null
    stop_after_existing: null
""".strip(),
        encoding="utf-8",
    )
    merged = mod.load_merged_ingestion_config()
    from services.ingestion.registry import merge_source_config

    defaults = mod.normalize_ingestion_defaults(merged.get("defaults"))
    src = merge_source_config(merged["sources"][0], defaults)
    assert src["max_list_pages"] == 2
    assert src["stop_after_existing"] == 5


def test_merge_local_overrides_source_fields(tmp_path, monkeypatch):
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text(
        """
version: 1
defaults:
  request_delay_sec: 2
sources:
  - id: kr36_ai
    display_name: 36氪
    enabled: true
    schedule_cron: "0 * * * *"
    max_list_pages: 2
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)

    save_ingestion_local(
        {
            "version": 1,
            "worker": {"poll_interval_sec": 8},
            "defaults": {"request_delay_sec": 3},
            "sources": {"kr36_ai": {"max_list_pages": 1, "schedule_cron": "15 * * * *"}},
        }
    )

    merged = mod.load_merged_ingestion_config()
    src = merged["sources"][0]
    assert merged["defaults"]["request_delay_sec"] == 3
    assert merged["worker"]["poll_interval_sec"] == 8
    assert src["max_list_pages"] == 1
    assert src["schedule_cron"] == "15 * * * *"


def test_build_local_from_public_roundtrip(tmp_path, monkeypatch):
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text(
        """
version: 1
defaults:
  request_delay_sec: 2
sources:
  - id: a
    display_name: A
    enabled: true
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)

    payload = {
        "version": 1,
        "worker": {"poll_interval_sec": 6},
        "defaults": {"request_delay_sec": 4},
        "sources": [{"id": "a", "display_name": "A", "enabled": False, "schedule_cron": "5 * * * *"}],
    }
    save_ingestion_local(build_local_from_public(payload))
    public = public_ingestion_settings()
    assert public["defaults"]["request_delay_sec"] == 4
    assert public["sources"][0]["enabled"] is False


def test_extract_defaults_for_local_persists_story_cluster():
    payload = {
        "schedule_cron": "0 * * * *",
        "ingest_performance": {
            "story_cluster_llm_on_ingest": True,
            "auto_llm_for_sa_on_ingest": False,
        },
        "story_cluster": {
            "event_match": {"mode": "shadow", "version": "event-v1"},
            "enabled": True,
            "title_threshold": 0.68,
            "hours_window": 96,
            "gray_low": 0.52,
            "story_match": {
                "enabled": True,
                "max_members": 4,
                "match_margin": 0.02,
            },
            "llm": {"enabled": False, "gray_high": 0.88, "min_confidence": 0.75},
            "embedding": {
                "enabled": True,
                "method": "api",
                "rule_weight": 0.5,
                "refine": {"enabled": False, "blended_low": 0.48},
            },
            "review": {"enabled": True, "scan_limit": 20, "merge_candidate_threshold": 0.6},
        },
    }
    extracted = extract_defaults_for_local(payload)
    assert extracted["ingest_performance"]["story_cluster_llm_on_ingest"] is True
    assert extracted["story_cluster"]["title_threshold"] == 0.68
    assert extracted["story_cluster"]["embedding"]["method"] == "api"
    assert extracted["story_cluster"]["story_match"]["max_members"] == 4
    assert extracted["story_cluster"]["embedding"]["refine"]["enabled"] is False
    assert extracted["story_cluster"]["review"]["scan_limit"] == 20
    assert extracted["story_cluster"]["event_match"] == {
        "mode": "shadow",
        "version": "event-v1",
        "time_window_hours": 96,
    }


def test_event_match_defaults_to_off():
    from services.ingestion.story_cluster_config import load_story_cluster_config

    assert load_story_cluster_config()["event_match"]["mode"] == "off"


def test_partial_story_cluster_update_preserves_existing_event_match():
    extracted = extract_defaults_for_local({"story_cluster": {"title_threshold": 0.69}})

    assert "event_match" not in extracted["story_cluster"]


def test_saved_story_cluster_settings_cannot_enable_event_enforcement():
    extracted = extract_defaults_for_local(
        {"story_cluster": {"event_match": {"mode": "enforce"}}}
    )

    assert extracted["story_cluster"]["event_match"]["mode"] == "shadow"


def test_persisted_enforcement_is_downgraded_until_explicit_validation(monkeypatch):
    from services.ingestion import settings
    from services.ingestion.story_cluster_config import load_story_cluster_config

    monkeypatch.setattr(
        settings,
        "load_merged_ingestion_config",
        lambda: {"defaults": {"story_cluster": {"event_match": {"mode": "enforce"}}}},
    )

    assert load_story_cluster_config()["event_match"]["mode"] == "shadow"
    assert load_story_cluster_config({"event_match": {"mode": "enforce"}})["event_match"]["mode"] == "enforce"


def test_story_cluster_event_mode_is_exposed_for_shadow_only():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / "static" / "settings.html").read_text(encoding="utf-8")
    script = (root / "static" / "js" / "settings_ingestion.js").read_text(encoding="utf-8")

    assert 'id="storyClusterEventMode"' in html
    assert 'value="shadow"' in html
    assert 'value="enforce" disabled' in html
    assert "event_match:" in script


def test_partial_payload_does_not_reset_story_cluster(tmp_path, monkeypatch):
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text("version: 1\ndefaults: {}\nsources: []\n", encoding="utf-8")
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)

    save_ingestion_local(
        build_local_from_public(
            {
                "version": 1,
                "worker": {"poll_interval_sec": 5},
                "defaults": {
                    "ingest_performance": {"story_cluster_llm_on_ingest": True},
                    "story_cluster": {"title_threshold": 0.65, "hours_window": 100},
                },
                "sources": [],
            }
        )
    )
    save_ingestion_local(
        build_local_from_public(
            {
                "version": 1,
                "worker": {"poll_interval_sec": 5},
                "defaults": {"request_delay_sec": 3},
                "sources": [],
            }
        )
    )
    local = load_ingestion_local()
    assert local["defaults"]["story_cluster"]["title_threshold"] == 0.65
    assert local["defaults"]["ingest_performance"]["story_cluster_llm_on_ingest"] is True
    assert local["defaults"]["request_delay_sec"] == 3


def test_local_story_cluster_wins_over_stale_effective_defaults(tmp_path, monkeypatch):
    from services.industry.config_loader import write_effective_cache
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text(
        """
version: 1
defaults:
  ingest_performance:
    story_cluster_llm_on_ingest: false
sources:
  - id: kr36_ai
    display_name: 36氪
    enabled: true
""".strip(),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("AINEWS_DISABLE_EFFECTIVE_CONFIG", raising=False)
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()

    save_ingestion_local(
        build_local_from_public(
            {
                "version": 1,
                "worker": {"poll_interval_sec": 5},
                "defaults": {
                    "ingest_performance": {"story_cluster_llm_on_ingest": True},
                    "story_cluster": {"title_threshold": 0.68},
                },
                "sources": [],
            }
        )
    )
    write_effective_cache(
        "tech/ai",
        {
            "ingestion": {
                "defaults": {
                    "ingest_performance": {"story_cluster_llm_on_ingest": False},
                    "story_cluster": {"title_threshold": 0.72},
                },
                "sources": [],
            }
        },
        manifest_hash="stale",
    )
    monkeypatch.setenv("AINEWS_ACTIVE_INDUSTRY_ID", "tech/ai")

    public = public_ingestion_settings()
    assert public["defaults"]["ingest_performance"]["story_cluster_llm_on_ingest"] is True
    assert public["defaults"]["story_cluster"]["title_threshold"] == 0.68


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 2),
        (2, 2),
        (1, 1),
        (4, 4),
        (0, 1),
        (9, 4),
        ("3", 3),
        ("nope", 2),
    ],
)
def test_crawl_concurrency_limit_clamps(raw, expected):
    from services.ingestion.settings import crawl_concurrency_limit

    cfg = {} if raw is None else {"worker": {"crawl_concurrency": raw}}
    assert crawl_concurrency_limit(cfg) == expected


def test_shipped_story_cluster_llm_defaults_off():
    from services.ingestion.settings import load_ingestion_base

    perf = load_ingestion_base()["defaults"]["ingest_performance"]
    assert perf["story_cluster_llm_on_ingest"] is False


def test_save_worker_crawl_concurrency_roundtrip(tmp_path, monkeypatch):
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text("version: 1\ndefaults: {}\nsources: []\n", encoding="utf-8")
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)
    mod.save_ingestion_local(
        {"version": 1, "worker": {"poll_interval_sec": 8, "crawl_concurrency": 3}, "defaults": {}, "sources": {}}
    )
    merged = mod.load_merged_ingestion_config()
    assert merged["worker"]["crawl_concurrency"] == 3
    assert mod.crawl_concurrency_limit(merged) == 3
