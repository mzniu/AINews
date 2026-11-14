from pathlib import Path


def test_media_agent_page_is_in_the_make_group():
    root = Path(__file__).resolve().parents[1]
    nav = (root / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    tabs = (root / "static/js/shared/tab_session.js").read_text(encoding="utf-8")
    html = (root / "static/media_agent.html").read_text(encoding="utf-8")
    library = (root / "static/js/ingestion_library.js").read_text(encoding="utf-8")
    shell = (root / "api/routes/main_routes.py").read_text(encoding="utf-8")
    sprites = (root / "static/icons/sprites.svg").read_text(encoding="utf-8")
    script = (root / "static/js/media_agent.js").read_text(encoding="utf-8")
    make = nav.split("label: '制作'", 1)[1].split("label: '发布中心'", 1)[0]
    assert make.index("自媒体 Agent") < make.index("打法学习")
    assert "href: '/media-agent'" in make
    assert '"/media-agent": "自媒体 Agent"' in tabs
    assert "把一篇资讯做成成片" in html
    assert "从资讯库选一篇" in html and "从热榜选一条" in html and "粘贴链接" in html
    assert "用 Agent 做这条" in library
    assert "做精品视频" not in library
    assert "继续精品" not in library
    assert "premium-video-btn" not in library
    assert "/api/premium-videos" in library
    assert '"/media-agent":1' in shell
    assert 'id="icon-agent"' in sprites
    assert "用这篇做精品视频" not in script
    assert "publish_href" not in script
    assert "/api/media-agent/works" not in script
    assert "/api/premium-videos" in script
    assert "/agree" in script
    assert "ainews-media-agent-work" in script
    assert "window.confirm" not in script


def test_old_premium_page_redirects_to_the_agent():
    import importlib.util
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "main_routes.py"
    spec = importlib.util.spec_from_file_location("main_routes_redirect", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router)
    response = TestClient(app).get("/premium-video/abc123xyz", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/media-agent?work=abc123xyz"
