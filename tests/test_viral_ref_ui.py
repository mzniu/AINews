from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


def test_dashboard_has_viral_ref_card():
    html = (STATIC / "dashboard.html").read_text(encoding="utf-8")
    assert "viralRefRecentList" in html
    assert "最近拆解任务" in html
    assert "爆款拆解" in html
    assert 'href="/viral-ref"' in html
    js = (STATIC / "js" / "dashboard.js").read_text(encoding="utf-8")
    assert "/api/viral-ref/jobs?limit=5" in js


def test_ingestion_library_has_viral_ref_controls():
    js = (STATIC / "js" / "ingestion_library.js").read_text(encoding="utf-8")
    assert "viralRefRenderBtn" in js
    assert "/api/ingestion/articles/" in js and "render-media" in js
    assert "generate-draft" in js


def test_nav_and_page_have_viral_ref():
    nav = (STATIC / "js" / "shared" / "app_nav.js").read_text(encoding="utf-8")
    assert "/viral-ref" in nav
    assert "爆款拆解" in nav
    page = (STATIC / "viral_ref.html").read_text(encoding="utf-8")
    assert "uploadForm" in page
    assert "scriptForm" in page
    assert "粘贴文案" in page
    assert "deleteBtn" in page
    assert "segmentTimeline" in page
    js = (STATIC / "js" / "viral_ref.js").read_text(encoding="utf-8")
    assert "/api/viral-ref/jobs/from-script" in js
    assert "nextStepPanel" in page
    assert "matchAssetsBtn" in page
    assert "按分镜配图" in page
    assert "/api/viral-ref/articles/" in js
    assert "generate-draft" in js
    lib = (STATIC / "js" / "ingestion_library.js").read_text(encoding="utf-8")
    assert "viral_ref_job" in lib


def test_interrupted_breakdown_offers_local_resume_and_separate_vision_consent():
    page = (STATIC / "viral_ref.html").read_text(encoding="utf-8")
    js = (STATIC / "js" / "viral_ref.js").read_text(encoding="utf-8")
    assert 'id="resumeBtn"' in page and "继续本地拆解" in page
    assert "job.can_resume" in js and "job.resume_vision" in js
    assert "job_id: id, vision, resume" in js
