from pathlib import Path


def test_media_agent_page_is_in_the_make_group():
    root = Path(__file__).resolve().parents[1]
    nav = (root / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    html = (root / "static/media_agent.html").read_text(encoding="utf-8")
    library = (root / "static/js/ingestion_library.js").read_text(encoding="utf-8")
    shell = (root / "api/routes/main_routes.py").read_text(encoding="utf-8")
    sprites = (root / "static/icons/sprites.svg").read_text(encoding="utf-8")
    script = (root / "static/js/media_agent.js").read_text(encoding="utf-8")
    make = nav.split("label: '制作'", 1)[1].split("label: '发布中心'", 1)[0]
    assert make.index("自媒体 Agent") < make.index("打法学习")
    assert "href: '/media-agent'" in make
    assert "把一篇资讯做成口播成片" in html
    assert "从资讯库选一篇" in html and "从热榜选一条" in html and "粘贴链接" in html
    assert "用 Agent 做这条" in library
    assert '"/media-agent":1' in shell
    assert 'id="icon-agent"' in sprites
    assert "window.confirm" not in script
    assert "action.label" in script
    assert "action.summary" in script
    assert "publish_href" in script
