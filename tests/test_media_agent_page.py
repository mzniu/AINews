import re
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
    header = html.split('<header class="ma-lead">', 1)[1].split("</header>", 1)[0]
    assert "把一篇资讯做成成片" not in header
    assert "从资讯库选一篇" in header and "从热榜选一条" in header and "粘贴链接" in header
    assert "ma-lead-actions" in header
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
    assert "job.error" in script
    assert "stageLabel" in script
    assert "productionModeLabel" in script
    assert "digital_human_news" in script
    assert "ainews-media-agent-work" in script
    assert "window.confirm" not in script
    assert 'id="mode"' not in html
    assert "计划模式" not in script
    assert "/mode" not in script
    assert "current.pending = '正在思考'" in script
    assert "ma-artifacts" in script
    assert "ma-shots" in script
    assert "function planPlaybook" in script
    assert "function scriptBody" in script
    assert "function openHot" in script
    assert "function renderTools" in script
    assert "current.activity" in script
    assert "ma-tool" in html
    assert "chapter.copy" in script
    assert "ma-chapter-copy" in script
    assert "data-article-id" in script
    assert "/api/media-agent/paste" in script
    assert "正在打开这条热榜" in script
    assert "articles?q=" in script and 'id="ma-search"' in script
    assert "showArticles(" not in script.split("async function openHot(", 1)[1].split("async function chooseArticle(", 1)[0]
    assert "/line-lock" in script and "锁定口播" in script
    assert "selectedShots" in script
    assert "panel('images'" in script
    assert "work-delete" in script
    assert "method: 'DELETE'" in script
    assert "配图" in script
    assert "/lines/" in script
    assert 'id="template"' in script
    assert "背景模板" in script
    assert "/activity" in script
    assert "function formatMessage" in script
    assert "function renderInline" in script
    assert "ma-md-title" in script
    assert "ma-md-title" in html
    assert "function linkifyPaths" in script
    assert "/open-path" in script
    assert "contextmenu" in script
    assert "右键打开所在文件夹" in script
    assert "listKind" in script
    assert "ma-status-line" in script
    assert "<p>${escapeText(message.body)}</p>" not in script
    versions = re.findall(
        r'(?:src|href)="/static/(js/media_agent\.js|(?:js|css)/media_agent_(?:recipes|remake(?:_[a-z]+)?)\.(?:js|css))\?v=(\d{8}[a-z]*)"',
        html,
    )
    assert sorted(asset for asset, _ in versions) == [
        "css/media_agent_recipes.css", "css/media_agent_remake.css", "js/media_agent.js",
        "js/media_agent_recipes.js", "js/media_agent_remake.js", "js/media_agent_remake_compare.js", "js/media_agent_remake_library.js",
        "js/media_agent_remake_storyboard.js", "js/media_agent_remake_styles.js", "js/media_agent_remake_writer.js",
    ]
    assert len({version for _, version in versions}) == 1
    assert html.index('media_agent_recipes.js') < html.index('media_agent.js?')
    assert html.index('media_agent_cutaways.js') < html.index('media_agent.js?')
    assert html.index('media_agent_remake.js') < html.index('media_agent.js?')
    assert "media_agent_cutaways.css" in html
    assert "data-cutaway" in script and "cutaway_editor" in script
    assert 'id="reference-tools"' in html


def test_media_agent_restores_and_finishes_activity_after_reload():
    root = Path(__file__).resolve().parents[1]
    script = (root / "static/js/media_agent.js").read_text(encoding="utf-8")
    open_work = script.split("async function openWork(id", 1)[1].split("threadHost.addEventListener", 1)[0]
    activity_watch = script.split("async function watchActivity(jobId", 1)[1].split("async function send(text)", 1)[0]

    assert "startActivityWatch(id)" in open_work
    assert "activity.busy" in activity_watch
    assert "observedBusy" in activity_watch
    assert "setSending(true)" in activity_watch
    assert "setSending(false)" in activity_watch
    assert "activityMonitor.waitForStart = activityMonitor.waitForStart || waitForStart" in activity_watch
    assert "openWork(jobId, {watchActivity: false})" in activity_watch
    assert "error.status = response.status" in script
    send = script.split("async function send(", 1)[1].split("document.getElementById('composer')", 1)[0]
    assert "plan_only: planOnly" in send
    assert "error.status === 409" in send
    assert "await openWork(jobId)" in send
    assert "input.value = cleaned" in send
    assert "if (!recoveredBusyTurn) setSending(false)" in send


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
