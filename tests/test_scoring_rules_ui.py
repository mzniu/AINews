"""Settings page includes scoring rules sub-panels."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_HTML = ROOT / "static" / "settings.html"
RULES_JS = ROOT / "static" / "js" / "settings_scoring_rules.js"
TABS_JS = ROOT / "static" / "js" / "settings_tabs.js"


def test_settings_html_has_scoring_rules_subpanels():
    html = SETTINGS_HTML.read_text(encoding="utf-8")
    js = RULES_JS.read_text(encoding="utf-8")
    assert "scoring-subpanel-signals" in html
    assert "scoring-subpanel-preview" in html
    assert "/api/ingestion/scoring/rules" in js
    assert "/api/ingestion/scoring/preview" in js


def test_main_settings_tabs_ignore_scoring_subtabs():
    """Sub-tabs use class settings-tab but must not run main panel switch (no data-tab)."""
    tabs = TABS_JS.read_text(encoding="utf-8")
    assert ".settings-tab[data-tab]" in tabs
    assert "scoring-subtab" not in tabs or "dataset.tab" in tabs
