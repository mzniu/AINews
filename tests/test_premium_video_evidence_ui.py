import io
import json
import re
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright


def _page_html() -> str:
    source = Path("static/premium_video.html").read_text(encoding="utf-8")
    styles = re.search(r"<style>([\s\S]*?)</style>", source).group(1)
    return f"""<!doctype html>
    <html><head><style>{styles}</style></head><body>
      <div class="pv-stage"></div>
      <div id="thread"></div>
      <main id="pv-plan"></main>
      <div id="pv-status"></div>
      <button id="agree"></button>
      <select id="pv-profile"></select>
      <section id="pv-cut-panel" hidden>
        <button id="pv-cut-toggle"></button>
        <video id="pv-player"></video>
        <a id="pv-open"></a>
      </section>
      <form id="composer"><textarea id="draft"></textarea><button type="submit"></button></form>
    </body></html>"""


def _image_bytes() -> bytes:
    image = Image.new("RGB", (320, 180), "#e63946")
    pixels = image.load()
    for y in range(90, 180):
        for x in range(160, 320):
            pixels[x, y] = (42, 157, 143)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _job() -> dict:
    return {
        "id": "job-1",
        "stage": "plan",
        "production_mode": "digital_human_news",
        "profile_id": "",
        "plan_json": json.dumps({
            "production_mode": "digital_human_news",
            "lines": [
                {
                    "id": "missing",
                    "chapter": "evidence",
                    "text": "Missing original evidence",
                    "evidence_asset_id": "gone",
                    "visual": {"type": "image", "image_id": "gone"},
                },
                {
                    "id": "valid",
                    "chapter": "evidence",
                    "text": "Crop evidence",
                    "evidence_asset_id": "img1",
                    "visual": {
                        "type": "image",
                        "image_id": "img1",
                        "crop": {"x": 0.25, "y": 0.25, "width": 0.5, "height": 0.5},
                    },
                },
            ],
        }),
        "materials_json": json.dumps({
            "images": [
                {"id": "img1", "source_title": "Official A", "source_url": "https://example.test/a"},
                {"id": "img2", "source_title": "Official B", "source_url": "javascript:alert(1)"},
                {"id": "broken", "source_title": "Missing file", "source_url": "https://example.test/broken"},
            ],
        }),
    }


def test_evidence_editor_handles_missing_images_crop_validation_and_save_failure():
    job = _job()
    image = _image_bytes()
    saved_plans = []
    page_errors = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.route(
                "https://app.test/premium-videos/job-1",
                lambda route: route.fulfill(content_type="text/html", body=_page_html()),
            )

            def api(route):
                request = route.request
                if request.method == "GET" and request.url.endswith("/api/premium-videos/job-1"):
                    route.fulfill(content_type="application/json", body=json.dumps({
                        "job": job,
                        "messages": [],
                        "profiles": [],
                        "agree_enabled": False,
                    }))
                    return
                if "/images/broken" in request.url:
                    route.fulfill(status=404, body="missing")
                    return
                if "/images/" in request.url:
                    route.fulfill(content_type="image/png", body=image)
                    return
                if request.method == "PUT":
                    saved_plans.append(json.loads(request.post_data or "{}"))
                    route.fulfill(status=422, content_type="application/json", body=json.dumps({"detail": "Simulated save failure"}))
                    return
                route.fulfill(status=404, body="{}")

            page.route("https://app.test/api/premium-videos/**", api)
            page.goto("https://app.test/premium-videos/job-1")
            page.add_script_tag(path="static/js/premium_video.js")
            page.locator("[data-evidence-line]").first.wait_for()

            editors = page.locator("[data-evidence-line]")
            assert editors.count() == 2
            missing = editors.nth(0)
            assert missing.locator("select").input_value() == ""
            assert missing.locator("select option").first.inner_text()

            editor = editors.nth(1)
            preview_error = editor.locator("[data-crop-preview-error]")
            editor.locator('[data-evidence-image]').select_option("broken")
            page.wait_for_function("""() => {
              const image = document.querySelectorAll('[data-evidence-line]')[1].querySelector('[data-crop-image]');
              return image && image.complete && image.naturalWidth === 0;
            }""")
            editor.locator("[data-evidence-save]").click()
            assert page.locator("#pv-status").inner_text()
            assert saved_plans == []

            editor.locator('[data-evidence-image]').select_option("img1")
            page.wait_for_function("""() => {
              const image = document.querySelectorAll('[data-evidence-line]')[1].querySelector('[data-crop-image]');
              return image && image.complete && image.naturalWidth === 320;
            }""")
            assert editor.locator("[data-crop-window]").is_visible()
            assert preview_error.is_hidden()

            editor.locator('[data-crop-field="x"]').fill("0.7")
            editor.locator('[data-crop-field="width"]').fill("0.5")
            assert preview_error.is_visible()
            editor.locator("[data-evidence-save]").click()
            assert saved_plans == []

            editor.locator('[data-crop-field="x"]').fill("0.1")
            editor.locator('[data-crop-field="width"]').fill("0.7")
            editor.locator("[data-evidence-image]").select_option("img2")
            page.wait_for_function("""() => {
              const image = document.querySelectorAll('[data-evidence-line]')[1].querySelector('[data-crop-image]');
              return image && image.complete && image.naturalWidth === 320 && image.src.endsWith('/img2');
            }""")
            assert editor.locator("[data-evidence-source-link]").is_hidden()
            assert editor.locator("[data-evidence-source-label]").inner_text() == "Official B"

            editor.locator("[data-evidence-save]").click()
            page.wait_for_function("document.querySelector('#pv-status').textContent === 'Simulated save failure'")
            assert len(saved_plans) == 1
            assert saved_plans[0]["lines"][1]["visual"]["image_id"] == "img2"
            assert editor.locator("[data-evidence-image]").input_value() == "img2"
            assert editor.locator('[data-crop-field="x"]').input_value() == "0.1"
            assert editor.locator("[data-evidence-save]").is_enabled()
            assert page_errors == []
        finally:
            browser.close()
