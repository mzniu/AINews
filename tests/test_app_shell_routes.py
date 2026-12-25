from pathlib import Path

from fastapi.testclient import TestClient

from web_server import app

ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app)


def test_app_shell_page_has_tab_bar_and_no_boot_script():
    res = client.get("/app")
    assert res.status_code == 200
    assert 'id="app-tab-bar"' in res.text
    assert 'id="app-tab-frames"' in res.text
    assert "ainews-shell-boot" not in res.text
    assert "tab_session.js?v=20261223-channel-radar-route-1" in res.text
    assert "app_nav.js?v=20261223-shell-nav-1" in res.text


def test_business_page_boot_script_is_first_in_head():
    res = client.get("/media-jobs")
    assert res.status_code == 200
    text = res.text
    assert "ainews-shell-boot" in text
    head = text.split("</head>", 1)[0]
    assert head.index("ainews-shell-boot") < head.index("theme.js") or "theme.js" not in head
    assert "encodeURIComponent" in text
    assert "/app?open=" in text
    assert "window.top !== window.self" in text
    assert "window.stop" in text


def test_dashboard_boot_script_precedes_theme():
    res = client.get("/")
    head = res.text.split("</head>", 1)[0]
    assert head.index("ainews-shell-boot") < head.index("/static/js/shared/theme.js")


def test_auth_and_onboarding_are_not_injected():
    auth = client.get("/auth.html")
    onboard = client.get("/onboarding.html")
    assert "ainews-shell-boot" not in auth.text
    assert "ainews-shell-boot" not in onboard.text


def test_app_shell_script_keeps_frames_without_hidden_attribute():
    text = (ROOT / "static/js/shared/app_shell.js").read_text(encoding="utf-8")
    for needle in (
        "openHref",
        "frameSrc",
        "ainews-open",
        "contentWindow === event.source",
        "dataset.stale",
        "inert",
        "notifyFrameActive",
        "ainews-tab-visibility",
        "setActivePath",
        "caches.delete",
        "_refresh",
    ):
        assert needle in text
    assert ".hidden" not in text
    assert "data-active" in text
    nav = (ROOT / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    assert "setIndustryLabel" in nav
    assert "if (industryLabel && !refresh)" in nav


def test_shell_neighbors_keep_hash_theme_and_desktop_apis():
    tabs = (ROOT / "static/js/settings_tabs.js").read_text(encoding="utf-8")
    assert "hashchange" in tabs
    assert 'data-tab="' in tabs or "data-tab=" in tabs
    theme = (ROOT / "static/js/shared/theme.js").read_text(encoding="utf-8")
    assert 'addEventListener("storage"' in theme or "addEventListener('storage'" in theme
    assert "STORAGE_KEY" in theme
    for name in ("static/js/settings_app_update.js", "static/js/settings_video_renderer.js"):
        src = (ROOT / name).read_text(encoding="utf-8")
        assert "window.top.__TAURI__" in src
        assert "window.__TAURI__" not in src.replace("window.top.__TAURI__", "")


def test_polling_pages_stop_timers_when_shell_hides_their_frames():
    for name in ("media_jobs.js", "crawl_jobs.js", "publish_queue.js"):
        text = (ROOT / "static/js" / name).read_text(encoding="utf-8")
        assert "ainews-tab-visibility" in text
        assert "event.source !== window.parent" in text
        assert "event.origin !== window.location.origin" in text
        assert "setShellTabActive(event.data.active)" in text


def test_desktop_entry_opens_app_shell():
    text = (ROOT / "desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    fn = text.split("fn main_entry_url", 1)[1].split("fn show_auth_page", 1)[0]
    assert fn.count("{}/app") >= 2
    assert "/onboarding.html" in fn
    assert 'navigate_main_window_app(app, "auth.html")' in text
