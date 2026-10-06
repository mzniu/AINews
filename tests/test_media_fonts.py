from pathlib import Path

from services.ingestion.media_fonts import (
    collect_typography_font_ids,
    default_font_id,
    font_entry_available,
    get_media_font,
    media_font_presets_for_api,
    media_fonts_for_api,
    remotion_font_style,
    resolve_font_id,
    resolve_typography_fonts,
)
from src.utils.config import Config


def test_default_font_ids():
    assert default_font_id("title") == "noto_sans_sc_bold"
    assert default_font_id("summary") == "noto_sans_sc"


def test_resolve_unknown_font_falls_back_to_role_default():
    assert resolve_font_id("no_such_font", role="title") == "noto_sans_sc_bold"


def test_remotion_font_style_noto_bold():
    style = remotion_font_style("noto_sans_sc_bold", role="title")
    assert style["fontWeight"] == 700
    assert "Noto Sans SC" in style["fontFamily"]


def test_media_fonts_for_api_includes_noto():
    ids = {row["id"] for row in media_fonts_for_api()}
    assert "noto_sans_sc_bold" in ids
    assert "jinling_sc" in ids


def test_media_font_presets_for_api():
    presets = media_font_presets_for_api()
    assert any(p["id"] == "flash_noto" for p in presets)


def test_resolve_typography_fonts_applies_preset():
    typo = resolve_typography_fonts({"font_preset": "archive_serif"})
    assert typo["subtitle_font_id"] == "noto_serif_sc"
    assert typo["title_font_id"] == "noto_sans_sc_bold"


def test_resolve_typography_fonts_does_not_override_explicit_ids():
    typo = resolve_typography_fonts(
        {"font_preset": "archive_serif", "summary_font_id": "msyh"}
    )
    assert typo["summary_font_id"] == "msyh"


def test_collect_typography_font_ids_unique():
    ids = collect_typography_font_ids(
        {
            "title_font_id": "noto_sans_sc_bold",
            "subtitle_font_id": "noto_sans_sc_bold",
            "summary_font_id": "noto_sans_sc",
        }
    )
    assert ids == ["noto_sans_sc_bold", "noto_sans_sc"]


def test_bundled_font_available_when_file_present():
    spec = {
        "id": "demo_font",
        "bundled_files": ["static/fonts/media/Demo.ttf"],
    }
    real = Config.ROOT_DIR / "static" / "fonts" / "media" / "Demo.ttf"
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_bytes(b"0")
    try:
        assert font_entry_available({**spec, "id": "demo_font"})
        assert get_media_font("noto_sans_sc")
    finally:
        if real.is_file():
            real.unlink()


def test_stage_remotion_font_faces_skips_builtin():
    from services.ingestion.remotion_render_service import _stage_remotion_font_faces

    faces = _stage_remotion_font_faces("test_article", ["noto_sans_sc_bold", "noto_sans_sc"])
    assert faces == []
