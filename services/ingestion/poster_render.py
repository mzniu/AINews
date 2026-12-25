"""poster_news template: PIL cover, body still, Remotion props, and Python video fallback."""
from __future__ import annotations

import math
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Union

from loguru import logger
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from services.ingestion.bgm_picker import is_energetic_news
from services.ingestion.cover_video_utils import BGM_VOLUME, fit_audio_clip_to_duration
from services.ingestion.media_fonts import resolve_python_font_path
from services.ingestion.poster_copy import (
    EDITORIAL_STRATEGIES,
    EMPHASIS_ROLES,
    POSTER_COPY_VERSION,
    resolve_poster_copy,
)
from src.utils.audio_loudness import measure_loudness
from src.utils.paths import get_data_dir, path_relative_to_data, resolve_local_asset_path
from utils.title_units import han_equiv_len

CANVAS_W = 1080
CANVAS_H = 1920
DEFAULT_PALETTE: dict[str, str] = {
    "ink": "#060912",
    "blue_a": "#1E40FF",
    "blue_b": "#2E8CFF",
    "ice": "#5CE1FF",
    "violet": "#7C5CFF",
    "gold_a": "#FFDE80",
    "gold_b": "#EEB040",
    "title_gold": "#FFD166",
    "text": "#F0F4FA",
    "body_text": "#DEE6F2",
    "muted": "#8A98B0",
}
DEFAULT_LAYOUT: dict[str, float] = {
    "title_top_percent": 8.0,
    "card_top_percent": 33.0,
    "card_bottom_percent": 70.5,
    "card_left_percent": 4.0,
    "card_right_percent": 96.0,
    "body_top_percent": 72.5,
    "text_width_percent": 90.0,
}
PORTRAIT_LAYOUT = {
    "title_top_percent": 6.0,
    "card_top_percent": 21.5,
    "card_bottom_percent": 61.5,
    "card_left_percent": 1.7,
    "card_right_percent": 98.3,
    "body_top_percent": 64.0,
    "body_bottom_percent": 88.0,
    "text_width_percent": 94.0,
}
DARK_TEXT = (14, 16, 26)
COVER_TITLE_TOP = 0.083
BODY_TITLE_BASE_SCALE = 0.62
COVER_CARD_BOX = (0.05, 0.485, 0.95, 0.86)
COVER_LINE_MIN_SIZE = 36
GRID_STEP = 54
NUMBER_RUN = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?(?:万亿|亿|万|千|百|[TBMKG%倍])?(?![A-Za-z\d.])")

Color = tuple[int, int, int]
RunColor = Union[Color, tuple[str, Color, Color]]


def _rgb(value: Any, fallback: Color = (255, 255, 255)) -> Color:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return fallback
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return fallback


def poster_palette(template: dict[str, Any] | None) -> dict[str, Color]:
    merged = {**DEFAULT_PALETTE, **((template or {}).get("palette") or {})}
    return {key: _rgb(value, _rgb(DEFAULT_PALETTE.get(key))) for key, value in merged.items()}


def poster_layout(template: dict[str, Any] | None) -> dict[str, float]:
    raw = (template or {}).get("layout") or {}
    out = dict(PORTRAIT_LAYOUT if _portrait(template or {}) else DEFAULT_LAYOUT)
    for key in out:
        try:
            if raw.get(key) is not None:
                out[key] = float(raw[key])
        except (TypeError, ValueError):
            continue
    return out


def canvas_size(template: dict[str, Any] | None) -> tuple[int, int]:
    canvas = (template or {}).get("canvas") or {}
    return int(canvas.get("width") or CANVAS_W), int(canvas.get("height") or CANVAS_H)


def load_poster_font(
    font_id: str | None, role: str, size: int, *, legacy: str = "msyhbd"
) -> ImageFont.FreeTypeFont:
    from utils.video_utils import _load_title_font_truetype

    path = resolve_python_font_path(font_id, role=role) if font_id else None
    if path:
        try:
            font = ImageFont.truetype(path, size)
        except OSError:
            font = None
        if font is not None:
            try:
                font.set_variation_by_name("Bold")
            except Exception:
                pass
            return font
    return _load_title_font_truetype(legacy, size)


def text_width(font: ImageFont.ImageFont, text: str) -> int:
    left, _, right, _ = font.getbbox(text)
    return right - left


def _char_uses_cjk_font(ch: str) -> bool:
    if not ch or ch.isascii():
        return False
    code = ord(ch)
    if 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF or 0xF900 <= code <= 0xFAFF:
        return True
    if 0x3000 <= code <= 0x303F or 0xFF00 <= code <= 0xFFEF:
        return True
    return False


def _script_runs(text: str) -> list[tuple[str, bool]]:
    if not text:
        return []
    runs: list[tuple[str, bool]] = []
    buffer = text[0]
    use_cjk = _char_uses_cjk_font(text[0])
    for ch in text[1:]:
        cjk = _char_uses_cjk_font(ch)
        if cjk == use_cjk:
            buffer += ch
        else:
            runs.append((buffer, use_cjk))
            buffer = ch
            use_cjk = cjk
    runs.append((buffer, use_cjk))
    return runs


def text_width_mixed(text: str, latin_font: ImageFont.ImageFont, cjk_font: ImageFont.ImageFont) -> int:
    total = 0
    for segment, use_cjk in _script_runs(text):
        font = cjk_font if use_cjk else latin_font
        total += text_width(font, segment)
    return total


def poster_label_fonts(typography: dict[str, Any], size: int) -> tuple[ImageFont.FreeTypeFont, ImageFont.FreeTypeFont]:
    """Latin label face (e.g. Space Grotesk) + summary face for CJK in source_label."""
    latin = load_poster_font(typography.get("label_font_id"), "subtitle", size)
    cjk = load_poster_font(typography.get("summary_font_id"), "summary", size, legacy="msyh")
    return latin, cjk


def fit_font(
    font_id: str | None, role: str, text: str, max_w: int, lo: int, hi: int, *, legacy: str = "msyhbd"
) -> ImageFont.FreeTypeFont:
    size = hi
    while size > lo:
        font = load_poster_font(font_id, role, size, legacy=legacy)
        if text_width(font, text) <= max_w:
            return font
        size -= 2
    return load_poster_font(font_id, role, lo, legacy=legacy)


def hgrad(size: tuple[int, int], c1: Color, c2: Color) -> Image.Image:
    width, height = max(1, size[0]), max(1, size[1])
    row = Image.new("RGB", (width, 1))
    pixels = row.load()
    for x in range(width):
        t = x / max(1, width - 1)
        pixels[x, 0] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    return row.resize((width, height))


def _glow_blob(canvas: Image.Image, center: tuple[int, int], radius: int, color: Color, alpha: int) -> None:
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    cx, cy = center
    ImageDraw.Draw(layer).ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(*color, alpha))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius * 0.55)))


def _light_sweeps(img: Image.Image, palette: dict[str, Color], s: float) -> None:
    width, height = img.size
    shapes = (
        (
            [(0, 150 * s), (230 * s, 0), (290 * s, 0), (0, 205 * s)],
            [(0, 232 * s), (330 * s, 0)],
        ),
        (
            [(width, height - 205 * s), (width - 290 * s, height), (width - 230 * s, height), (width, height - 150 * s)],
            [(width, height - 232 * s), (width - 330 * s, height)],
        ),
    )
    fill = hgrad((width, height), palette["blue_a"], palette["ice"]).convert("RGBA")
    for polygon, hair in shapes:
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon(polygon, fill=255)
        band = Image.new("RGBA", img.size, (0, 0, 0, 0))
        band.paste(fill, (0, 0), mask)
        img.alpha_composite(band.filter(ImageFilter.GaussianBlur(28 * s)))
        img.alpha_composite(band)
        ImageDraw.Draw(img).line(hair, fill=(220, 240, 255, 170), width=max(1, int(2 * s)))


@lru_cache(maxsize=8)
def _background(width: int, height: int, palette_items: tuple, strength: float) -> Image.Image:
    palette = dict(palette_items)
    s = width / CANVAS_W
    img = Image.new("RGBA", (width, height), (*palette["ink"], 255))
    _glow_blob(img, (int(width * 0.85), int(height * 0.88)), int(420 * s), palette["blue_a"], int(120 * strength))
    _glow_blob(img, (int(width * 0.08), int(height * 0.05)), int(360 * s), palette["violet"], int(70 * strength))
    grid = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(grid)
    step = max(8, int(GRID_STEP * s))
    for x in range(0, width, step):
        draw.line((x, 0, x, height), fill=(120, 160, 255, 14))
    for y in range(0, height, step):
        draw.line((0, y, width, y), fill=(120, 160, 255, 14))
    dot = 1.5 * s
    for x in range(0, width, step):
        for y in range(0, height, step):
            draw.ellipse((x - dot, y - dot, x + dot, y + dot), fill=(150, 190, 255, 40))
    img.alpha_composite(grid)
    _light_sweeps(img, palette, s)
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).ellipse((-width * 0.25, -height * 0.15, width * 1.25, height * 1.15), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(160 * s))
    shade = Image.new("RGBA", (width, height), (0, 0, 0, 150))
    shade.putalpha(ImageChops.invert(mask).point(lambda v: int(v * 0.6)))
    img.alpha_composite(shade)
    return img


def render_poster_background(
    width: int, height: int, palette: dict[str, Color], *, strength: float = 1.0
) -> Image.Image:
    return _background(width, height, tuple(sorted(palette.items())), float(strength)).copy()


def _gradient_text(img: Image.Image, xy: tuple[int, int], text: str, font, c1: Color, c2: Color) -> None:
    left, top, right, bottom = font.getbbox(text)
    width, height = right - left + 4, bottom - top + 4
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).text((-left + 2, -top + 2), text, font=font, fill=255)
    fill = hgrad((width, height), c1, c2).convert("RGBA")
    fill.putalpha(mask)
    x, y = xy
    origin = (int(x + left - 2), int(y + top - 2))
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    glow.paste(fill, origin, fill)
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(14)))
    img.alpha_composite(fill, origin)


def _parallelogram(img: Image.Image, box: tuple[int, int, int, int], c1: Color, c2: Color, slant: int) -> None:
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).polygon([(slant, 0), (width, 0), (width - slant, height), (0, height)], fill=255)
    fill = hgrad((width, height), c1, c2).convert("RGBA")
    ImageDraw.Draw(fill).line((slant, 1, width, 1), fill=(255, 255, 255, 150), width=2)
    fill.putalpha(mask)
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow.paste((*c2, 120), (x0, y0 + 8), mask)
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    img.alpha_composite(fill, (x0, y0))


def draw_runs(
    img: Image.Image,
    y: int,
    runs: list[tuple[str, RunColor]],
    font,
    center_x: int,
    *,
    shadow: bool = False,
) -> tuple[int, int]:
    total = sum(text_width(font, text) for text, _ in runs)
    x0 = center_x - total // 2
    x = x0
    draw = ImageDraw.Draw(img)
    for text, color in runs:
        if isinstance(color, tuple) and color and color[0] == "grad":
            _gradient_text(img, (x, y), text, font, color[1], color[2])
        else:
            if shadow:
                layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
                ImageDraw.Draw(layer).text((x, y + 6), text, font=font, fill=(0, 0, 0, 200))
                img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(10)))
            draw.text((x, y), text, font=font, fill=color)
        x += text_width(font, text)
    return x0, total


def _split_numbers(text: str, base: Color, highlight: Color) -> list[tuple[str, RunColor]]:
    runs: list[tuple[str, RunColor]] = []
    pos = 0
    for match in NUMBER_RUN.finditer(text):
        if match.start() > pos:
            runs.append((text[pos:match.start()], base))
        runs.append((match.group(0), highlight))
        pos = match.end()
    if pos < len(text):
        runs.append((text[pos:], base))
    return runs


def cover_line_runs(
    text: str, role: str, emphasis: str, palette: dict[str, Color]
) -> list[tuple[str, RunColor]]:
    base = DARK_TEXT if role == "subject" else palette["text"]
    segments: list[tuple[str, bool]] = [(text, False)]
    if emphasis and role in EMPHASIS_ROLES and emphasis in text:
        head, tail = text.split(emphasis, 1)
        segments = [(head, False), (emphasis, True), (tail, False)]
    runs: list[tuple[str, RunColor]] = []
    for segment, is_emphasis in segments:
        if not segment:
            continue
        if is_emphasis:
            color: RunColor = (
                ("grad", palette["ice"], palette["violet"]) if role == "number" else palette["gold_a"]
            )
            runs.append((segment, color))
        elif role == "number":
            runs.extend(_split_numbers(segment, base, palette["gold_a"]))
        else:
            runs.append((segment, base))
    return runs


def _emphasis_underline(
    img: Image.Image, font, text: str, emphasis: str, x0: int, y: int, palette: dict[str, Color]
) -> None:
    s = img.width / CANVAS_W
    word = emphasis.rstrip("！!")
    if not word:
        return
    start = x0 + text_width(font, text[: text.index(emphasis)]) + int(4 * s)
    width = max(1, text_width(font, word))
    bar = hgrad((width, max(2, int(6 * s))), palette["ice"], palette["violet"]).convert("RGBA")
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    glow.alpha_composite(bar, (start, y))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(8)))
    img.alpha_composite(bar, (start, y))


def _draw_card(
    img: Image.Image,
    box: tuple[int, int, int, int],
    content: Image.Image,
    palette: dict[str, Color],
) -> None:
    s = img.width / CANVAS_W
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    radius = int(26 * s)
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle(box, radius, outline=(*palette["blue_b"], 220), width=max(2, int(10 * s)))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(22 * s)))
    panel = Image.new("RGBA", (width, height), (10, 16, 32, 255))
    source = content.convert("RGBA")
    inset = int(24 * s)
    scale = min((width - inset) / source.width, (height - inset) / source.height)
    fitted = source.resize(
        (max(1, int(source.width * scale)), max(1, int(source.height * scale))), Image.Resampling.LANCZOS
    )
    panel.alpha_composite(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=255)
    panel.putalpha(mask)
    img.alpha_composite(panel, (x0, y0))
    ring = Image.new("L", (width, height), 0)
    ImageDraw.Draw(ring).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius, outline=255, width=max(1, int(3 * s))
    )
    border = hgrad((width, height), palette["ice"], palette["violet"]).convert("RGBA")
    border.putalpha(ring)
    img.alpha_composite(border, (x0, y0))


def cover_line_font(
    font_id: str | None, text: str, role: str, width: int, *, scale: float = 1.0
) -> tuple[ImageFont.FreeTypeFont, int]:
    s = width / CANVAS_W
    factor = max(0.35, min(1.0, float(scale)))
    hi = int((84 if role == "result" else 112) * s * factor)
    lo = max(8, int(COVER_LINE_MIN_SIZE * s * factor))
    limit = int(width * 0.88 * (0.86 if role == "result" else 1.0))
    return fit_font(font_id, "title", text, limit, lo, hi), limit


def _scaled_title_gap(line_h: int, role: str, s: float, scale: float) -> int:
    factor = max(0.35, min(1.0, float(scale)))
    base = 44 if role in ("subject", "result") else 34
    return line_h + int(base * s * factor)


def _title_stack_height(copy: dict[str, Any], template: dict[str, Any], scale: float) -> int:
    width, height = canvas_size(template)
    s = width / CANVAS_W
    typography = template.get("typography") or {}
    font_id = typography.get("cover_font_id") or typography.get("title_font_id")
    emphasis = copy.get("cover_emphasis") or ""
    total = 0
    for line in copy.get("cover_lines") or []:
        role, text = line["role"], line["text"]
        font, _ = cover_line_font(font_id, text, role, width, scale=scale)
        total += _scaled_title_gap(font.size, role, s, scale)
    return total


def body_title_font_scale(copy: dict[str, Any], template: dict[str, Any]) -> float:
    width, height = canvas_size(template)
    layout = poster_layout(template)
    s = width / CANVAS_W
    available = int(height * (layout["card_top_percent"] - layout["title_top_percent"]) / 100) - int(24 * s)
    if not (copy.get("cover_lines") or []):
        return 1.0
    for scale in (BODY_TITLE_BASE_SCALE, 0.56, 0.5, 0.46, 0.42):
        if _title_stack_height(copy, template, scale) <= max(available, int(120 * s)):
            return scale
    return 0.42


def _run_tone_for_remotion(color: RunColor, palette: dict[str, Color]) -> str:
    if isinstance(color, tuple) and color and color[0] == "grad":
        return "gradient"
    if color == DARK_TEXT:
        return "dark"
    if color in (palette["gold_a"], palette["title_gold"]):
        return "gold"
    if color == palette["ice"]:
        return "number"
    return "plain"


def _serialize_runs_for_remotion(
    runs: list[tuple[str, RunColor]], palette: dict[str, Color]
) -> list[dict[str, str]]:
    return [{"text": text, "tone": _run_tone_for_remotion(color, palette)} for text, color in runs if text]


def _editorial(template: dict[str, Any]) -> bool:
    return template.get("copy_strategy") in EDITORIAL_STRATEGIES


def _portrait(template: dict[str, Any]) -> bool:
    return template.get("copy_strategy") == POSTER_COPY_VERSION


def _fit_lines(texts, font_id, role, limit, size, *, legacy="msyhbd"):
    """Uniform size for a block, including long Latin names and manual headings."""
    font = load_poster_font(font_id, role, max(1, int(size)), legacy=legacy)
    widest = max((text_width(font, line) for line in texts), default=0)
    while widest > limit and font.size > 1:
        size = max(1, min(font.size - 1, int(font.size * limit / widest)))
        font = load_poster_font(font_id, role, size, legacy=legacy)
        widest = max((text_width(font, line) for line in texts), default=0)
    return font


def _editorial_titles(copy: dict[str, Any], template: dict[str, Any]) -> list[dict[str, Any]]:
    width, height = canvas_size(template)
    s = width / CANVAS_W
    layout = poster_layout(template)
    typo = template.get("typography") or {}
    lines = copy.get("title_lines") or [row["text"] for row in copy.get("cover_lines", [])]
    if not lines:
        return []
    available = height * (layout["card_top_percent"] - layout["title_top_percent"]) / 100
    max_size = min((typo.get("title_font_size") or 80) * s, (available - 12 * s) / len(lines) / 1.2)
    font = _fit_lines(lines, typo.get("title_font_id"), "title", width * layout["text_width_percent"] / 100, max_size)
    return [
        {"text": line, "fontSize": font.size, "tone": "gold" if index == len(lines) - 1 and index else "plain"}
        for index, line in enumerate(lines)
    ]


def video_title_line_specs(copy: dict[str, Any], template: dict[str, Any]) -> list[dict[str, Any]]:
    """Measure headline lines once for the native and browser renderers."""
    if _portrait(template):
        return _portrait_titles(copy, template)
    if _editorial(template):
        return _editorial_titles(copy, template)
    cover_lines = list(copy.get("cover_lines") or [])
    if not cover_lines:
        return [
            {
                "text": spec["text"],
                "tone": spec["tone"],
                "fontSize": spec["fontSize"],
                "runs": [{"text": spec["text"], "tone": spec["tone"]}],
            }
            for spec in title_line_specs(copy, template)
        ]
    width, _ = canvas_size(template)
    typography = template.get("typography") or {}
    palette = poster_palette(template)
    font_id = typography.get("cover_font_id") or typography.get("title_font_id")
    emphasis = str(copy.get("cover_emphasis") or "")
    scale = body_title_font_scale(copy, template)
    specs: list[dict[str, Any]] = []
    for line in cover_lines:
        role, text = line["role"], line["text"]
        font, _ = cover_line_font(font_id, text, role, width, scale=scale)
        runs = cover_line_runs(text, role, emphasis, palette)
        entry: dict[str, Any] = {
            "text": text,
            "role": role,
            "fontSize": int(font.size),
            "runs": _serialize_runs_for_remotion(runs, palette),
        }
        if role in ("subject", "result"):
            entry["bar"] = "gold" if role == "subject" else "blue"
        if role in ("hook", "number"):
            entry["shadow"] = True
        if role == "number" and emphasis and emphasis in text:
            entry["emphasisUnderline"] = True
        specs.append(entry)
    return specs


def draw_poster_title_stack(
    img: Image.Image,
    copy: dict[str, Any],
    template: dict[str, Any],
    *,
    y: int,
    scale: float = 1.0,
) -> int:
    width, _ = canvas_size(template)
    s = width / CANVAS_W
    palette = poster_palette(template)
    typography = template.get("typography") or {}
    font_id = typography.get("cover_font_id") or typography.get("title_font_id")
    emphasis = str(copy.get("cover_emphasis") or "")
    center_x = width // 2
    slant = max(8, int(22 * s * max(0.35, scale)))
    for line in copy.get("cover_lines") or []:
        role, text = line["role"], line["text"]
        font, _ = cover_line_font(font_id, text, role, width, scale=scale)
        line_h = font.size
        runs = cover_line_runs(text, role, emphasis, palette)
        if role in ("subject", "result"):
            colors = (palette["gold_a"], palette["gold_b"]) if role == "subject" else (palette["blue_a"], palette["blue_b"])
            pad = int(46 * s * max(0.35, scale))
            text_w = text_width(font, text)
            box = (
                center_x - text_w // 2 - pad,
                y - int(8 * s * scale),
                center_x + text_w // 2 + pad,
                y + line_h + int(14 * s * scale),
            )
            _parallelogram(img, box, colors[0], colors[1], slant=slant)
            draw_runs(img, y - int(6 * s * scale), runs, font, center_x)
            y += _scaled_title_gap(line_h, role, s, scale)
            continue
        x0, _ = draw_runs(img, y, runs, font, center_x, shadow=role in ("hook", "number"))
        if role == "number" and emphasis and emphasis in text:
            _emphasis_underline(
                img, font, text, emphasis, x0, y + line_h + int(12 * s * scale), palette
            )
        y += _scaled_title_gap(line_h, role, s, scale)
    return y


@lru_cache(maxsize=6)
def _round_mask(width: int, height: int, radius: int) -> Image.Image:
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=255)
    return mask


_PRODUCT_NAME = re.compile(
    r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]*(?:[-_.+][A-Za-z0-9]+)*"
    r"(?: \d+(?:\.\d+)*(?![A-Za-z0-9.%％]))?(?: (?:Pro Max|Pro|Max|Ultra|Plus|Mini|Air|Lite)(?![A-Za-z]))?",
    re.IGNORECASE,
)
_HEADLINE_FIGURE = re.compile(
    r"(?<![A-Za-z0-9.\-])(?:大约|约|近|超过|至少|最多|不到|超)?\d+(?:,\d{3})*(?:\.\d+)?"
    r"\s*(?:万亿|千万|百万|十万|亿|万|千|百)?"
    r"(?:个百分点|行代码|美元|欧元|人民币|元|倍|毫秒|秒钟?|分钟|小时|天|周|个月|人|款|台|项|张|次|行|个|"
    r"英寸|像素|[%％]|[kmgt]?hz|[kmgt]?b(?:ps)?|[mkμ]s|[km]?w|万亿|亿|万)(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def _headline_runs(line: str, hint: str, index: int, used: set[str]) -> list[dict[str, str]]:
    """Use exact substrings. Keep versions, decimal places and units in the same span."""
    figures = list(_HEADLINE_FIGURE.finditer(line))
    names = [m for m in _PRODUCT_NAME.finditer(line) if len(m[0]) > 1 and m[0].upper() not in {"AI", "API"}]
    candidates = []
    if isinstance(hint, str) and hint and hint in line and re.search(r"\w", hint):
        start = line.index(hint)
        end = start + len(hint)
        for token in figures + names:
            if token.start() < end and token.end() > start:
                start, end = min(start, token.start()), max(end, token.end())
        candidates.append(line[start:end])
    # A comparable pair of shares is more useful than a year or generic acronym.
    if figures and ("%" in line or "％" in line or index == 1):
        candidates.extend(m[0] for m in sorted(figures, key=lambda m: ("%" in m[0], "行代码" in m[0]), reverse=True))
    candidates.extend(m[0] for m in sorted(names, key=lambda m: len(m[0]), reverse=True))
    candidates.extend(m[0] for m in figures)
    if index == 0:
        subject = re.match(r"(.{2,7}?)(?:正式)?(?:发布|推出|上线|开源|新增|宣布|更新|支持|可用)", line)
        if subject:
            candidates.append(subject[1])
    for word in candidates:
        if word.casefold() in used or word == line or han_equiv_len(word) > 10:
            continue
        if re.fullmatch(r"\d+(?:年|月|日)?|AI|API|发布|推出|官方|示例|新增|功能|支持|预计", word, re.IGNORECASE):
            continue
        left, _, right = line.partition(word)
        used.add(word.casefold())
        tone = "gold" if _HEADLINE_FIGURE.search(word) or (index and not _PRODUCT_NAME.search(word)) else "number"
        return [{"text": text, "tone": color} for text, color in (
            (left, "plain"), (word, tone), (right, "plain"),
        ) if text]
    return [{"text": line, "tone": "plain"}]


def _portrait_titles(copy, template, *, cover=False):
    """Share the measured heights and baselines with the browser renderer."""
    width, height = canvas_size(template)
    s = width / CANVAS_W
    layout = poster_layout(template)
    typo = template.get("typography") or {}
    font_id = (typo.get("cover_font_id") if cover else None) or typo.get("title_font_id")
    cover_lines = [row["text"] for row in copy.get("cover_lines", [])]
    lines = (cover_lines if cover else copy.get("title_lines")) or cover_lines or copy.get("title_lines") or []
    if not lines:
        return []
    top = round(height * layout["title_top_percent"] / 100)
    bottom = _window_box(template)[1] - round(14 * s)
    x0, _, x1, _ = _window_box(template)
    limit = min(width * layout["text_width_percent"] / 100, width - 60 * s, x1 - x0 - 20 * s)
    slot = max(1, min(round((typo.get("title_font_size") or 82) * 1.23 * s), (bottom - top) // len(lines)))
    top += max(0, (bottom - top - slot * len(lines)) // 2)
    specs = []
    hints = copy.get("cover_highlights" if cover else "title_highlights") or []
    used: set[str] = set()
    for i, line in enumerate(lines):
        bar = i == len(lines) - 1
        runs = [{"text": line, "tone": "plain"}]
        if not bar and i < 2 and typo.get("highlight_keywords", True):
            runs = _headline_runs(line, hints[i] if i < len(hints) else "", i, used)
        font = _fit_lines([line], font_id, "title", limit - (24 * s if bar else 0), slot / 1.23)
        specs.append({
            "text": line, "fontSize": font.size, "top": top + i * slot, "height": slot,
            "tone": "plain", "runs": runs, **({"bar": "blue"} if bar else {}),
        })
    return specs


def _portrait_caption(copy, template):
    """Keep one complete summary readable across every shot, including a single-image story."""
    width, height = canvas_size(template)
    s = width / CANVAS_W
    layout = poster_layout(template)
    typo = template.get("typography") or {}
    x0, _, x1, media_bottom = _window_box(template)
    y0 = max(media_bottom + round(12 * s), round(height * layout["body_top_percent"] / 100))
    y1 = min(height, max(y0 + round(64 * s), round(height * layout["body_bottom_percent"] / 100)))
    inset = max(round(33 * s), round((x1 - x0 - width * layout["text_width_percent"] / 100) / 2))
    limit = max(1, x1 - x0 - 2 * inset - 4)
    room = max(1, y1 - y0 - round(54 * s))
    font_id = typo.get("summary_font_id")
    size = max(1, round((typo.get("summary_font_size") or 43) * s))
    lines = list(copy["body_lines"])
    # Prefer the author's sentence boundaries. Wrap only when doing so improves readability.
    font = _fit_lines(lines, font_id, "summary", limit, min(size, room / max(1, len(lines)) / 1.28), legacy="msyh")
    if font.size < size * 0.95:
        trial = load_poster_font(font_id, "summary", size, legacy="msyh")
        wrapped = [part for line in lines for part in _caption_break(line, trial, limit)]
        alt = _fit_lines(wrapped, font_id, "summary", limit, min(size, room / max(1, len(wrapped)) / 1.28), legacy="msyh")
        if alt.size > font.size:
            font, lines = alt, wrapped
    step = min(round(font.size * 1.34), room // max(1, len(lines)))
    return {
        "lines": [[{"text": line, "tone": "plain"}] for line in lines],
        "fontSize": font.size, "lineHeight": step,
        "panel": {"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0, "inset": inset},
    }


def _portrait_motion_settings(template: dict[str, Any]) -> tuple[bool, float, float]:
    motion = ((template.get("video") or {}).get("background_motion") or {})
    if not isinstance(motion, dict):
        motion = {}
    try:
        cycle_sec = min(60.0, max(6.0, float(motion.get("cycle_sec") or 14)))
        strength = min(1.0, max(0.0, float(motion.get("strength", 0.8))))
    except (TypeError, ValueError):
        cycle_sec, strength = 14.0, 0.8
    return bool(motion.get("enabled", True)), cycle_sec, strength


def _paint_waves(img, palette, seconds, cycle, strength, *, title_top, panel_bottom):
    """Composite only in the two empty margins. Never tint text, figures or footage."""
    width, height = img.size
    phase = seconds % cycle / cycle * math.tau
    for side, space in enumerate((title_top, height - panel_bottom)):
        if space < 8:
            continue
        sign = 1 if side == 0 else -1
        start = 0 if side == 0 else height
        p = phase * sign + side * 2.3
        unit = min(height, space / (0.064 if side == 0 else 0.108))
        tracks = [[], [], []]
        for i in range(65):
            x = i / 64
            angle = (x * 1.28 + 0.18 * side) * math.pi + p
            wave = 0.025 * math.sin(angle) + 0.012 * math.sin(x * 7 - 2 * p)
            gap = 0.013 + 0.012 * math.cos(angle + p)
            for points, factor in zip(tracks, (0, 1, 1.35)):
                y = (0.010 if side == 0 else 0.04) + wave + factor * gap
                points.append((round(x * width), start + round(y * unit * sign)))
        # Clip the moving linework to the safe area even for custom templates.
        band_h = min(space, round(unit * 0.12))
        if not band_h:
            continue
        top = 0 if side == 0 else height - band_h
        band = img.crop((0, top, width, top + band_h))
        draw = ImageDraw.Draw(band, "RGBA")
        tracks = [[(x, y - top) for x, y in track] for track in tracks]
        for which, color, weight, alpha in (
            (0, "blue_a", 88, 30), (0, "blue_a", 58, 36), (0, "violet", 34, 31),
            (0, "ice", 16, 24), (0, "ice", 4, 185), (1, "violet", 3, 162), (2, "ice", 2, 80),
        ):
            # A single polygon avoids double-blending the translucent joins of a polyline.
            half = max(0.5, weight * unit / CANVAS_H / 2)
            points = [(x, y - half) for x, y in tracks[which]]
            points.extend((x, y + half) for x, y in reversed(tracks[which]))
            draw.polygon(points, (*palette[color], round(alpha * strength)))
        img.paste(band, (0, top))


def _paint_shot_progress(img, box, panel_top, palette, index, count, progress):
    x0, _, x1, y1 = box
    s = img.width / CANVAS_W
    if panel_top - y1 < 18 * s or count < 1:
        return
    gap = 12 * s
    length = ((x1 - x0) - gap * (count + 1)) / count
    if length <= 0:
        return
    y, r = (panel_top + y1) / 2, max(1, round(3 * s))
    draw = ImageDraw.Draw(img, "RGBA")
    for i in range(count):
        x = x0 + gap + (length + gap) * i
        fill = 1.0 if i < index else progress if i == index else 0.0
        draw.rounded_rectangle((x, y - r, x + length, y + r), r, (191, 205, 255, 64))
        if fill > 0:
            draw.rounded_rectangle((x, y - r, x + length * fill, y + r), r, palette["ice"])


def _paint_title_intro(img, titles, clear_header, box, seconds, strength):
    """Reuse the typeset lines. Each settles once, followed by a single glint across the bar."""
    if seconds >= 1.12:
        return
    left, _, right, _ = box
    s = img.width / CANVAS_W
    for i in reversed(range(len(titles))):
        line = titles[i]
        y, h = line["top"], line["height"]
        offset = (1 - min(1.0, max(0.0, (seconds - i * 0.075) / 0.42))) ** 3 * strength
        bounds = (0, y, img.width, y + h)
        shift_y = min(max(0, box[1] - y - h), round(offset * 12 * s))
        if offset > 0:
            original = img.crop(bounds)
            under = clear_header.crop(bounds)
            img.paste(under, bounds)
            img.paste(Image.blend(original, under, offset * 0.30), (0, y + shift_y))
        sweep = (seconds - 0.22) / 0.90
        if line.get("bar") and 0 < sweep < 1:
            w = right - left
            center = w * (sweep * 1.5 - 0.25)
            y += shift_y
            bar = img.crop((left, y, right, y + h))
            draw = ImageDraw.Draw(bar, "RGBA")
            for j in range(1, 17):
                half = w * 0.18 * j / 16
                shift = h * 0.2
                draw.polygon([(center + a + b, row) for a, b, row in (
                    (-half, shift, 0), (half, shift, 0), (half, -shift, h), (-half, -shift, h),
                )], (152, 239, 255, round(6 * strength)))
            img.paste(bar, (left, y), _round_mask(w, h, round(17 * s)))


def _portrait_sheet(copy, template, palette, *, cover):
    width, height = canvas_size(template)
    s = width / CANVAS_W
    # Blur at a reduced resolution. The stationary sheet is painted once per video.
    bg = Image.new("RGBA", (max(1, width // 6), max(1, height // 6)), palette["ink"])
    _glow_blob(bg, (bg.width // 7, bg.height // 3), int(bg.width * 0.7), palette["blue_a"], 124)
    _glow_blob(bg, (bg.width, int(bg.height * 0.66)), int(bg.width * 0.72), palette["violet"], 114)
    img = bg.resize((width, height), Image.Resampling.BICUBIC)
    decor = Image.new("RGBA", img.size)
    draw = ImageDraw.Draw(decor)
    step = max(1, round(38 * s))
    for x in range(step // 2, width, step):
        for y in range(step // 2, height, step):
            draw.ellipse((x, y, x + 2 * s, y + 2 * s), fill=(218, 228, 255, 32))
    cap = _portrait_caption(copy, template)
    panel = cap["panel"]
    left, top = panel["left"], panel["top"]
    right, bottom = left + panel["width"], top + panel["height"]
    draw.rounded_rectangle(
        (left, top, right, bottom), radius=round(32 * s), fill=(9, 22, 82, 113),
        outline=(196, 210, 255, 107), width=max(1, round(2 * s)),
    )
    img.alpha_composite(decor)
    draw = ImageDraw.Draw(img)
    typo = template.get("typography") or {}
    title_id = (typo.get("cover_font_id") if cover else None) or typo.get("title_font_id")
    titles = _portrait_titles(copy, template, cover=cover)
    clear_header = img.crop((0, 0, width, _window_box(template)[1])).convert("RGB")
    for line in titles:
        font = load_poster_font(title_id, "title", line["fontSize"])
        y, h = line["top"], line["height"]
        if line.get("bar"):
            bar = (left, y, right, y + h - 1)
            strip = hgrad((right - left, h), palette["blue_a"], palette["blue_b"])
            img.paste(strip, bar[:2], _round_mask(strip.width, h, round(17 * s)))
        _, ascent, _, descent = font.getbbox(line["text"], anchor="ls")
        baseline = y + (h - ascent - descent) // 2
        cursor = (width - sum(font.getlength(run["text"]) for run in line["runs"])) / 2
        for run in line["runs"]:
            color = _tone_color(run["tone"], palette, title=True)
            draw.text((cursor, baseline), run["text"], font=font, fill=color, anchor="ls")
            cursor += font.getlength(run["text"])
    font = load_poster_font(typo.get("summary_font_id"), "summary", cap["fontSize"], legacy="msyh")
    line_h = cap["lineHeight"]
    y = top + (panel["height"] - len(cap["lines"]) * line_h) // 2
    for runs in cap["lines"]:
        draw.text((left + panel["inset"], y + line_h // 2), runs[0]["text"], font=font, fill=palette["body_text"], anchor="lm")
        y += line_h
    return img.convert("RGB"), titles, clear_header, panel


def _draw_archive_label(img, template):
    s = img.width / CANVAS_W
    x0, _, _, y1 = _window_box(template)
    left, bottom = x0 + round(18 * s), y1 - round(18 * s)
    font_id = (template.get("typography") or {}).get("summary_font_id")
    font = load_poster_font(font_id, "summary", max(1, round(26 * s)))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((left, bottom - 46 * s, left + 136 * s, bottom), radius=10 * s, fill=(10, 15, 50))
    draw.text((left + 68 * s, bottom - 23 * s), "资料画面", font=font, fill="white", anchor="mm")


def _editorial_background(template, palette):
    width, height = canvas_size(template)
    img = Image.new("RGBA", (width, height), palette["ink"])
    _glow_blob(img, (int(width * 0.92), int(height * 0.15)), int(width * 0.72), palette["blue_a"], 78)
    _glow_blob(img, (0, int(height * 0.93)), int(width * 0.65), palette["violet"], 54)
    return img


def _media_gain(image: Image.Image) -> float:
    # Use the same gentle gain for the entire clip, including GIFs, to avoid flicker.
    preview = image.convert("L").resize((80, 54), Image.Resampling.BOX)
    stats = ImageStat.Stat(preview)
    if stats.stddev[0] < 10:
        return 1.0
    return round(min(1.26, max(1.0, 1 + (78 - stats.mean[0]) / 155)), 3)


def _lift_media(image: Image.Image, gain: float) -> Image.Image:
    if gain <= 1:
        return image
    table = [min(255, round(i * gain)) for i in range(256)]
    if image.mode == "RGBA":
        return image.point(table * 3 + list(range(256)))
    return image.convert("RGB").point(table * 3)


def _dark_side_padding(image: Image.Image) -> int:
    """Find symmetrical near-black pillarboxing only. Preserve every non-uniform column."""
    width, height = image.size
    if width < 120 or width <= height or "A" in image.getbands():
        return 0
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    color = rgb.getpixel((0, 0))
    if max(color) > 32:
        return 0
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, color))
    bounds = diff.point(([0] * 10 + [255] * 246) * 3).getbbox()
    if not bounds:
        return 0
    left, right = bounds[0], width - bounds[2]
    if abs(left - right) > width * 0.015 or not width * 0.05 <= min(left, right) <= width * 0.25:
        return 0
    return min(left, right) - 2


def _path_gain(path: str, *, portrait_clip: dict | None = None) -> float:
    if _is_video(path):
        return 1.0
    asset = resolve_local_asset_path(path)
    if asset and asset.is_file():
        try:
            with Image.open(asset) as image:
                if portrait_clip is not None and not getattr(image, "is_animated", False):
                    padding = _dark_side_padding(image)
                    if padding:
                        portrait_clip["sideInset"] = padding / image.width
                return _media_gain(image)
        except OSError:
            pass
    return 1.0


def _editorial_cover(copy, image, template):
    width, height = canvas_size(template)
    s = width / CANVAS_W
    palette = poster_palette(template)
    typo = template.get("typography") or {}
    img = _editorial_background(template, palette)
    draw = ImageDraw.Draw(img)
    lines = copy.get("cover_lines") or []
    emphasis = copy.get("cover_emphasis") or ""
    x = round(56 * s)
    card_y = round(height * (0.40 if len(lines) <= 2 else 0.445))
    top = round(height * 0.102)
    per_line = (card_y - top - 52 * s) / max(1, len(lines))
    font_id = typo.get("cover_font_id") or typo.get("title_font_id")
    sizes = [
        _fit_lines([line["text"]], font_id, "title", width - 2 * x, min(135 * s, per_line * 0.82))
        for line in lines
    ]
    y = top + int((per_line * len(lines) - sum(font.size for font in sizes) - (len(lines)-1)*26*s) / 2)
    for index, (line, font) in enumerate(zip(lines, sizes)):
        text = line["text"]
        if emphasis or index != len(lines) - 1:
            color = palette["text"]
        else:
            color = palette["title_gold"]
        if emphasis and emphasis in text and line["role"] in EMPHASIS_ROLES:
            before, _, after = text.partition(emphasis)
            cursor = x
            for part, tone in ((before, "text"), (emphasis, "title_gold"), (after, "text")):
                if part:
                    draw.text((cursor, y + font.size), part, font=font, fill=palette[tone], anchor="ls")
                    cursor += text_width(font, part)
        else:
            draw.text((x, y + font.size), text, font=font, fill=color, anchor="ls")
        y += font.size + round(26 * s)
    left, bottom = round(width * 0.027), round(height * 0.922)
    _draw_card(img, (left, card_y, width - left, bottom), _lift_media(image, _media_gain(image)), palette)
    issue = (template.get("chrome") or {}).get("issue_label")
    if issue:
        font = load_poster_font(typo.get("label_font_id"), "subtitle", round(26*s))
        y = round(height * 0.953)
        draw.text((x, y), str(issue), font=font, fill=palette["muted"], anchor="lm")
        draw.line((x + text_width(font, str(issue)) + round(26*s), y, width - x, y), fill=palette["blue_b"], width=max(1, round(s*2)))
    return img.convert("RGB")


def render_poster_cover_image(
    draft: dict[str, Any] | None,
    image: Image.Image,
    template: dict[str, Any],
    *,
    date_text: str | None = None,
) -> Image.Image:
    width, height = canvas_size(template)
    s = width / CANVAS_W
    palette = poster_palette(template)
    typography = template.get("typography") or {}
    chrome = template.get("chrome") or {}
    if _portrait(template):
        return _PosterSheet(draft, template, cover=True).frame(image)
    copy = resolve_poster_copy(draft, strategy_version=template.get("copy_strategy"))
    if _editorial(template):
        return _editorial_cover(copy, image, template)
    img = render_poster_background(width, height, palette, strength=1.0)

    y = int(height * COVER_TITLE_TOP)
    if copy.get("cover_lines"):
        draw_poster_title_stack(img, copy, template, y=y, scale=1.0)
    else:
        center_x = width // 2
        for spec in title_line_specs(copy, template):
            font = load_poster_font(typography.get("title_font_id"), "title", int(spec["fontSize"]))
            draw_runs(
                img,
                y,
                [(spec["text"], _tone_color(spec["tone"], palette, title=True))],
                font,
                center_x,
            )
            y += int(TITLE_LINE_STEP * s)

    card = tuple(int(value * total) for value, total in zip(COVER_CARD_BOX, (width, height, width, height)))
    _draw_card(img, card, image, palette)
    issue = str(chrome.get("issue_label") or "").strip()
    if issue:
        small = load_poster_font(typography.get("label_font_id"), "subtitle", int(20 * s))
        ImageDraw.Draw(img).text(
            (int(60 * s), height - int(56 * s)), issue, font=small, fill=palette["muted"]
        )
    return img.convert("RGB")


def _data_rel(path: Path) -> str:
    return path_relative_to_data(path)


def render_poster_cover(
    *,
    article_id: str,
    draft: dict[str, Any] | None,
    image_path: str,
    template: dict[str, Any],
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    asset = resolve_local_asset_path(image_path)
    if asset is None or not asset.is_file():
        return {"success": False, "error": f"cover_source_missing: {image_path}"}
    with Image.open(asset) as source:
        cover = render_poster_cover_image(draft, source.convert("RGB"), template)
    out_dir = Path(output_dir) if output_dir else get_data_dir() / "publish" / "covers"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{article_id}_cover.jpg"
    cover.save(out_path, format="JPEG", quality=92)
    rel = _data_rel(out_path)
    logger.info(f"Poster cover rendered for {article_id}: {rel}")
    return {
        "success": True,
        "cover_path": rel,
        "source_image": image_path,
        "width": cover.width,
        "height": cover.height,
        "layout_kind": "poster_news",
    }


TITLE_LINE_STEP = 74
BODY_LINE_STEP = 46
LONG_IMAGE_RATIO = 1.6
POSTER_CLIP_ENTER_FRAMES = 14
TURN_PREFIXES = ("更重磅的是", "更关键的是", "更重要的是", "甚至", "但", "不过", "网友：")
WINDOW_FILL = (8, 12, 22)
WINDOW_BORDER = (60, 90, 150)
VIDEO_SUFFIXES = (".mp4", ".webm", ".mov")
GIF_SUFFIXES = (".gif",)


def _is_video(path: str) -> bool:
    return str(path or "").lower().endswith(VIDEO_SUFFIXES)


def _is_gif(path: str) -> bool:
    return str(path or "").lower().endswith(GIF_SUFFIXES)


def order_poster_clips(paths: list[str], durations: list[float]) -> tuple[list[str], list[float]]:
    pairs = sorted(zip(paths, durations), key=lambda pair: 1 if _is_video(pair[0]) else 0)
    return [path for path, _ in pairs], [float(duration) for _, duration in pairs]


def title_line_specs(copy: dict[str, Any], template: dict[str, Any]) -> list[dict[str, Any]]:
    width, _ = canvas_size(template)
    typography = template.get("typography") or {}
    lines = list(copy.get("title_lines") or [])
    gold_count = 2 if len(lines) >= 4 else 1
    hi = int(typography.get("title_font_size") or 50)
    lo = int(typography.get("title_font_min_size") or 40)
    max_w = int(width * poster_layout(template)["text_width_percent"] / 100)
    specs = []
    for index, text in enumerate(lines):
        font = fit_font(typography.get("title_font_id"), "title", text, max_w, lo, hi)
        specs.append({"text": text, "tone": "gold" if index < gold_count else "plain", "fontSize": int(font.size)})
    return specs


def body_line_runs(line: str) -> list[dict[str, str]]:
    if han_equiv_len(line) <= 8 and line.startswith(TURN_PREFIXES):
        return [{"text": line, "tone": "turn"}]
    runs: list[dict[str, str]] = []
    pos = 0
    for match in NUMBER_RUN.finditer(line):
        if match.start() > pos:
            runs.append({"text": line[pos:match.start()], "tone": "plain"})
        runs.append({"text": match.group(0), "tone": "number"})
        pos = match.end()
    if pos < len(line):
        runs.append({"text": line[pos:], "tone": "plain"})
    return runs


def _tone_color(tone: str, palette: dict[str, Color], *, title: bool) -> Color:
    if tone in ("gold", "turn"):
        return palette["title_gold"]
    if tone == "number":
        return palette["ice"]
    return palette["text"] if title else palette["body_text"]


def _window_box(template: dict[str, Any]) -> tuple[int, int, int, int]:
    width, height = canvas_size(template)
    layout = poster_layout(template)
    return (
        int(width * layout["card_left_percent"] / 100),
        int(height * layout["card_top_percent"] / 100),
        int(width * layout["card_right_percent"] / 100),
        int(height * layout["card_bottom_percent"] / 100),
    )


def _long_ratio(template: dict[str, Any]) -> float:
    try:
        return float(((template.get("video") or {}).get("long_image_scroll_ratio")) or LONG_IMAGE_RATIO)
    except (TypeError, ValueError):
        return LONG_IMAGE_RATIO


def poster_clip_enter_progress(t: float, fps: int) -> float:
    """Ease-out cubic progress 0→1 for the first moments of each poster clip."""
    enter_sec = POSTER_CLIP_ENTER_FRAMES / max(1, fps)
    if enter_sec <= 0:
        return 1.0
    raw = min(1.0, max(0.0, float(t) / enter_sec))
    return 1.0 - (1.0 - raw) ** 3


def _apply_clip_enter_layer(layer: Image.Image, enter: float) -> Image.Image:
    if enter >= 0.999:
        return layer
    width, height = layer.size
    scale = 0.985 + 0.015 * enter
    target_w = max(1, int(width * scale))
    target_h = max(1, int(height * scale))
    scaled = layer.resize((target_w, target_h), Image.Resampling.LANCZOS)
    out = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    out.alpha_composite(scaled, ((width - target_w) // 2, (height - target_h) // 2))
    return out


def _prepared_window_media(
    content: Image.Image,
    width: int,
    height: int,
    long_ratio: float,
) -> tuple[str, Any]:
    """Resize a hero once. Scroll and enter still change every frame."""
    # The source owns its cache so a recycled Python object id can never display another article.
    key = (width, height, long_ratio)
    cached = getattr(content, "_poster_window", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    source = content.convert("RGBA")
    if source.height / max(1, source.width) >= long_ratio:
        tall_h = max(height, int(source.height * width / source.width))
        prepared: tuple[str, Any] = ("scroll", source.resize((width, tall_h), Image.Resampling.LANCZOS))
    else:
        scale = min(width / source.width, height / source.height)
        fitted = source.resize(
            (max(1, int(source.width * scale)), max(1, int(source.height * scale))),
            Image.Resampling.LANCZOS,
        )
        origin = ((width - fitted.width) // 2, (height - fitted.height) // 2)
        prepared = ("fit", (fitted, origin))
    if prepared[0] == "scroll":
        content._poster_window = (key, prepared)
    return prepared


def _window_media_layer(
    width: int,
    height: int,
    content: Image.Image,
    *,
    scroll: float,
    long_ratio: float,
) -> Image.Image:
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    kind, payload = _prepared_window_media(content, width, height, long_ratio)
    if kind == "scroll":
        tall = payload
        top = int((tall.height - height) * min(1.0, max(0.0, scroll)))
        layer.alpha_composite(tall.crop((0, top, width, top + height)))
    else:
        fitted, origin = payload
        layer.alpha_composite(fitted, origin)
    return layer


class _PortraitStill:
    """Prepare one softened backdrop and one full-detail foreground per still."""

    def __init__(self, source, box):
        width, height = box[2] - box[0], box[3] - box[1]
        inset = _dark_side_padding(source)
        if inset:
            source = source.crop((inset, 0, source.width - inset, source.height))
        source = source.convert("RGB")
        fit = min(width / source.width, height / source.height)
        size = (max(1, round(fit * source.width)), max(1, round(fit * source.height)))
        self.image = source.resize(size, Image.Resampling.LANCZOS)
        small = ImageOps.fit(source, (max(1, width // 8), max(1, height // 8)), centering=(0.5, 0.5))
        blur = small.filter(ImageFilter.GaussianBlur(small.width * 0.026))
        tint = Image.blend(Image.new("RGB", small.size, WINDOW_FILL), blur, 0.38)
        self.backdrop = tint.resize((width, height), Image.Resampling.BILINEAR)

    def frame(self, position, strength):
        scale = 1 - strength * 0.0875 * (1 - position)
        panel = self.backdrop.copy()
        size = tuple(max(1, round(n * scale)) for n in self.image.size)
        image = self.image if size == self.image.size else self.image.resize(size, Image.Resampling.BILINEAR)
        panel.paste(image, ((panel.width - image.width) // 2, (panel.height - image.height) // 2))
        return panel


def _place_portrait_panel(img, box, panel, palette):
    s = img.width / CANVAS_W
    radius = max(1, round(22 * s))
    bounds = (0, 0, panel.width - 1, panel.height - 1)
    ImageDraw.Draw(panel).rounded_rectangle(bounds, radius, outline=palette["violet"], width=max(1, round(5 * s)))
    img.paste(panel, box[:2], _round_mask(*panel.size, radius))


def _draw_window(
    img: Image.Image,
    box: tuple[int, int, int, int],
    content: Image.Image,
    palette: dict[str, Color],
    *,
    scroll: float,
    long_ratio: float,
    enter: float = 1.0,
    rounded: bool = False,
) -> None:
    s = img.width / CANVAS_W
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    media = _apply_clip_enter_layer(
        _window_media_layer(width, height, content, scroll=scroll, long_ratio=long_ratio),
        enter,
    )
    panel = Image.new("RGBA", (width, height), (*WINDOW_FILL, 255))
    panel.alpha_composite(media)
    if rounded:
        _place_portrait_panel(img, box, panel, palette)
        return
    img.alpha_composite(panel, (x0, y0))
    draw = ImageDraw.Draw(img)
    draw.rectangle(box, outline=(*WINDOW_BORDER, 255), width=1)
    length, thick = int(36 * s), max(1, int(4 * s))
    for px, py, dx, dy in ((x0, y0, 1, 1), (x1, y1, -1, -1)):
        draw.line((px, py, px + length * dx, py), fill=palette["ice"], width=thick)
        draw.line((px, py, px, py + length * dy), fill=palette["ice"], width=thick)


def _caption_groups(lines: list[str], count: int) -> list[list[str]]:
    """Keep whole sentences and balance them across the actual, usable shots."""
    count = max(1, count)
    if not lines:
        return [[] for _ in range(count)]
    if len(lines) < count:
        return [[lines[i * len(lines) // count]] for i in range(count)]
    edges = [round(i * len(lines) / count) for i in range(count + 1)]
    return [lines[a:b] for a, b in zip(edges, edges[1:])]


def _caption_break(line: str, font, limit: int) -> list[str]:
    if text_width(font, line) <= limit:
        return [line]
    breaks = [
        i for i in range(1, len(line))
        if line[i] not in "，。！？；：、,.!?）”%》"
        and not re.match(r"[a-zA-Z0-9.-]{2}", line[i - 1:i + 1])
    ]
    if not breaks:
        return [line]
    # A comma between two complete phrases beats a midpoint inside a Chinese word.
    clauses = [
        i for i in breaks if line[i - 1] in "，；：,;"
        and min(han_equiv_len(line[:i]), han_equiv_len(line[i:])) >= 6
        and max(text_width(font, line[:i]), text_width(font, line[i:])) <= limit
    ]
    if clauses:
        breaks = clauses

    def cost(i):
        return abs(i - len(line) / 2) - (3 if line[i - 1] in "，、；： " else 0)
    cut = min(breaks, key=cost)
    return [part.strip() for part in (line[:cut], line[cut:]) if part.strip()]


def _editorial_caption(copy, template, index, count):
    width, height = canvas_size(template)
    s = width / CANVAS_W
    layout = poster_layout(template)
    typo = template.get("typography") or {}
    limit = int(width * layout["text_width_percent"] / 100)
    size = int((typo.get("summary_font_size") or 48) * s)
    font_id = typo.get("summary_font_id")
    font = load_poster_font(font_id, "summary", max(1, size), legacy="msyh")
    group = _caption_groups(copy["body_lines"], count)[index]
    lines = [part for line in group for part in _caption_break(line, font, limit)]
    room = height * (0.946 - layout["body_top_percent"] / 100) - 68 * s
    if len(lines) > 3:
        lines = group
    size = min(size, room / max(1, len(lines)) / 1.36)
    font = _fit_lines(lines, font_id, "summary", limit, size, legacy="msyh")
    return {
        "lines": [body_line_runs(line) for line in lines],
        "fontSize": font.size,
        "archive": index in (template.get("archive_indices") or []),
    }


def _paint_editorial_text(img, template, palette, copy, index, count):
    width, height = img.size
    s = width / CANVAS_W
    layout = poster_layout(template)
    typo = template.get("typography") or {}
    draw = ImageDraw.Draw(img)
    x = int((100 - layout["text_width_percent"]) * width / 200)
    y = round(height * layout["title_top_percent"] / 100)
    titles = video_title_line_specs(copy, template)
    for spec in titles:
        font = load_poster_font(typo.get("title_font_id"), "title", spec["fontSize"])
        draw.text((x, y + font.size), spec["text"], font=font, fill=_tone_color(spec["tone"], palette, title=True), anchor="ls")
        y += round(font.size * 1.20)

    y = round(height * layout["body_top_percent"] / 100)
    progress = f"{index+1:02d} / {count:02d}"
    number_font = load_poster_font(typo.get("label_font_id"), "subtitle", max(1, round(30*s)))
    draw.text((x, y + round(18*s)), progress, font=number_font, fill=palette["ice"], anchor="lm")
    left = x + round(132*s)
    if index in (template.get("archive_indices") or []):
        label_font = load_poster_font(typo.get("summary_font_id"), "summary", max(1, round(28*s)))
        draw.text((left, y + round(18*s)), "资料画面", font=label_font, fill=palette["body_text"], anchor="lm")
        left += round(144*s)
    step = (width - x - left) / count
    for i in range(count):
        color = palette["ice"] if i == index else palette["blue_b"] if i < index else WINDOW_BORDER
        draw.rounded_rectangle(
            (left + step*i, y + round(15*s), left + step*(i+1) - 10*s, y + round(21*s)),
            radius=max(1, round(3*s)), fill=color,
        )
    caption = _editorial_caption(copy, template, index, count)
    font = load_poster_font(typo.get("summary_font_id"), "summary", caption["fontSize"], legacy="msyh")
    y += round(66*s)
    for line in caption["lines"]:
        cursor = x
        for run in line:
            color = _tone_color(run["tone"], palette, title=False)
            draw.text((cursor, y + font.size), run["text"], font=font, fill=color, anchor="ls")
            cursor += text_width(font, run["text"])
        y += round(1.36 * font.size)


class _PosterSheet:
    """Reuse stationary text and artwork until the active shot changes."""

    def __init__(
        self, draft: dict[str, Any] | None, template: dict[str, Any], date_text: str | None = None, *, cover=False,
    ):
        self.draft = draft
        self.template = template
        self.palette = poster_palette(template)
        self.long_ratio = _long_ratio(template)
        self.box = _window_box(template)
        self.copy = resolve_poster_copy(draft, strategy_version=template.get("copy_strategy"))
        self.cover = cover
        self.motion_enabled, self.motion_cycle_sec, self.motion_strength = _portrait_motion_settings(template)
        self._page = None
        if _portrait(template):
            self._base, self._titles, self._clear_header, self._panel = _portrait_sheet(
                self.copy, template, self.palette, cover=cover,
            )
        elif _editorial(template):
            self._base = _editorial_background(template, self.palette)
        else:
            self._base = self._paint_base()
            self._paint_caption(self._base)

    def _paint_base(self) -> Image.Image:
        width, height = canvas_size(self.template)
        palette = self.palette
        layout = poster_layout(self.template)
        typography = self.template.get("typography") or {}
        copy = self.copy
        img = render_poster_background(width, height, palette, strength=0.5)
        center_x = width // 2
        y = int(height * layout["title_top_percent"] / 100)
        if copy.get("cover_lines"):
            scale = body_title_font_scale(copy, self.template)
            draw_poster_title_stack(img, copy, self.template, y=y, scale=scale)
        else:
            s = width / CANVAS_W
            for spec in title_line_specs(copy, self.template):
                font = load_poster_font(typography.get("title_font_id"), "title", int(spec["fontSize"]))
                draw_runs(img, y, [(spec["text"], _tone_color(spec["tone"], palette, title=True))], font, center_x)
                y += int(TITLE_LINE_STEP * s)
        return img

    def _paint_caption(self, img: Image.Image) -> None:
        width, height = img.size
        s = width / CANVAS_W
        palette = self.palette
        layout = poster_layout(self.template)
        typography = self.template.get("typography") or {}
        copy = self.copy
        body_font = load_poster_font(
            typography.get("summary_font_id"),
            "summary",
            int(int(typography.get("summary_font_size") or 30) * s),
            legacy="msyh",
        )
        y = int(height * layout["body_top_percent"] / 100)
        center_x = width // 2
        for line in copy["body_lines"]:
            runs = [(run["text"], _tone_color(run["tone"], palette, title=False)) for run in body_line_runs(line)]
            draw_runs(img, y, runs, body_font, center_x)
            y += int(BODY_LINE_STEP * s)

    def frame(
        self,
        image: Image.Image,
        *,
        scroll: float = 0.0,
        window_enter: float = 1.0,
        shot_index: int = 0,
        shot_count: int = 1,
        gain: float | None = None,
        time_sec: float = 0.0,
        shot_progress: float | None = None,
        media_panel: Image.Image | None = None,
    ) -> Image.Image:
        if media_panel is None and _editorial(self.template):
            if gain is None:
                gain = _media_gain(image)
            if gain > 1:
                image = _lift_media(image, gain)
        if _portrait(self.template):
            img = self._base.copy()
            if self.motion_enabled and not self.cover and self.motion_strength > 0:
                _paint_waves(
                    img, self.palette, time_sec, self.motion_cycle_sec, self.motion_strength,
                    title_top=self._titles[0]["top"] if self._titles else self.box[1],
                    panel_bottom=self._panel["top"] + self._panel["height"],
                )
                if shot_progress is not None:
                    _paint_title_intro(img, self._titles, self._clear_header, self.box, time_sec, self.motion_strength)
                    _paint_shot_progress(img, self.box, self._panel["top"], self.palette,
                                         shot_index, shot_count, shot_progress)
            if media_panel is None and image.height < self.long_ratio * image.width and (
                self.cover or (shot_progress is None and window_enter >= 1)
            ):
                media_panel = _PortraitStill(image, self.box).frame(1, 0)
        elif _editorial(self.template):
            if self._page != (shot_index, shot_count):
                self._page_img = self._base.copy()
                _paint_editorial_text(
                    self._page_img, self.template, self.palette, self.copy, shot_index, shot_count,
                )
                self._page = (shot_index, shot_count)
            img = self._page_img.copy()
        else:
            img = self._base.copy()
        if media_panel is not None:
            _place_portrait_panel(img, self.box, media_panel, self.palette)
        else:
            _draw_window(
                img, self.box, image, self.palette, scroll=scroll,
                long_ratio=self.long_ratio, enter=window_enter, rounded=_portrait(self.template),
            )
        if _portrait(self.template) and shot_index in (self.template.get("archive_indices") or []):
            _draw_archive_label(img, self.template)
        return img if img.mode == "RGB" else img.convert("RGB")


def render_poster_body_frame(
    draft: dict[str, Any] | None,
    image: Image.Image,
    template: dict[str, Any],
    *,
    date_text: str | None = None,
    scroll: float = 0.0,
    window_enter: float = 1.0,
    shot_index: int = 0,
    shot_count: int = 1,
    time_sec: float = 0.0,
) -> Image.Image:
    return _PosterSheet(draft, template, date_text).frame(
        image,
        scroll=scroll,
        shot_index=shot_index,
        shot_count=shot_count,
        window_enter=window_enter,
        time_sec=time_sec,
    )


def _image_aspect(path: str) -> float:
    if _is_video(path):
        return 0.0
    asset = resolve_local_asset_path(path)
    if asset is None or not asset.is_file():
        return 0.0
    try:
        with Image.open(asset) as img:
            return round(img.height / max(1, img.width), 4)
    except OSError:
        return 0.0


def _poster_bgm_volume(path: Path | None, template: dict[str, Any], duration: float) -> float:
    """Limit hot masters to -15 LUFS over the part heard in a music-only poster."""
    if not path or duration <= 0 or not is_energetic_news(template.get("video") or {}):
        return BGM_VOLUME
    try:
        lufs = measure_loudness(str(path), duration=duration)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return BGM_VOLUME
    if not math.isfinite(lufs) or lufs <= -15:
        return BGM_VOLUME
    return min(BGM_VOLUME, 10 ** ((-15 - lufs) / 20))


def build_poster_video_props(
    *,
    article_id: str,
    draft: dict[str, Any] | None,
    image_paths: list[str],
    durations: list[float],
    bgm_path: str,
    template: dict[str, Any],
    stage: Callable[[str, int], str],
    date_text: str | None = None,
) -> dict[str, Any]:
    copy = resolve_poster_copy(draft, strategy_version=template.get("copy_strategy"))
    paths, ordered = order_poster_clips(list(image_paths), list(durations))
    images = [
        {
            "path": stage(path, index),
            "duration": duration,
            "aspect": _image_aspect(path),
            "isVideo": _is_video(path),
            "isGif": _is_gif(path),
        }
        for index, (path, duration) in enumerate(zip(paths, ordered))
    ]
    if _editorial(template):
        card = _portrait_caption(copy, template) if _portrait(template) else None
        for index, item in enumerate(images):
            if card is not None:
                item["caption"] = {**card, "archive": index in (template.get("archive_indices") or [])}
            else:
                item["caption"] = _editorial_caption(copy, template, index, len(images))
            gain = _path_gain(paths[index], portrait_clip=item if card is not None else None)
            if gain > 1:
                item["gain"] = gain
    return {
        "articleId": article_id,
        "titleLines": video_title_line_specs(copy, template),
        "bodyLines": [body_line_runs(line) for line in copy["body_lines"]],
        "images": images,
        "audioPath": stage(bgm_path, len(paths)) if bgm_path else "",
        "bgmVolume": _poster_bgm_volume(resolve_local_asset_path(bgm_path), template, sum(ordered)),
        "longImageRatio": _long_ratio(template),
        "template": {**template, "layout": poster_layout(template)} if _portrait(template) else template,
    }


def render_poster_video(
    *,
    article_id: str,
    draft: dict[str, Any] | None,
    image_paths: list[str],
    bgm_path: str,
    template: dict[str, Any],
    durations: list[float],
) -> dict[str, Any]:
    import numpy as np
    from moviepy import AudioFileClip, ImageClip, VideoClip, concatenate_videoclips

    from services.ingestion.hero_animation import hero_frame_at, load_hero_animation
    from src.utils.paths import to_data_url_path, use_writable_workdir

    fps = int((template.get("canvas") or {}).get("fps") or 30)
    long_ratio = _long_ratio(template)
    enter_sec = POSTER_CLIP_ENTER_FRAMES / max(1, fps)
    sheet = _PosterSheet(draft, template)
    motion_enabled = _portrait(template) and sheet.motion_enabled and sheet.motion_strength > 0
    paths, ordered = order_poster_clips(list(image_paths), list(durations))
    clips = []
    available = []
    for path, duration in zip(paths, ordered):
        if _is_video(path):
            continue
        asset = resolve_local_asset_path(path)
        if asset is None or not asset.is_file():
            continue
        duration = float(duration)
        try:
            anim = load_hero_animation(asset)
        except Exception as exc:
            logger.warning("Poster hero load failed {}: {}", asset, exc)
            continue
        available.append((anim, duration))
    start_sec = 0.0
    previous_panel = None
    archives = template.get("archive_indices") or []
    for index, (anim, duration) in enumerate(available):
        first = anim.frames[0]
        gain = _media_gain(first) if _editorial(template) else 1.0
        if not anim.animated:
            first = _lift_media(first, gain)
        page = {"shot_index": index, "shot_count": len(available), "gain": gain if anim.animated else 1.0}
        aspect = first.height / max(1, first.width)
        scroll_long = (not anim.animated) and aspect >= long_ratio

        if motion_enabled or anim.animated or scroll_long:
            still = _PortraitStill(first, sheet.box) if motion_enabled and not (anim.animated or scroll_long) else None
            if (index in archives) != (index - 1 in archives):
                previous_panel = None

            def make_frame(
                t,
                _anim=anim,
                _first=first,
                _sheet=sheet,
                _dur=duration,
                _scroll_long=scroll_long,
                _page=page,
                _fps=fps,
                _start=start_sec,
                _still=still,
                _previous=previous_panel,
            ):
                frame = max(0, round(t * _fps))
                count = max(1, round(_dur * _fps))
                progress = min(1.0, frame / max(1, count - 1))
                panel = None
                if _still is not None:
                    position = 1 - progress if _page["shot_index"] % 2 else progress
                    panel = _still.frame(position, _sheet.motion_strength)
                    fade = min(round(_fps * 0.27), count // 3)
                    if _previous is not None and frame < fade:
                        fraction = (frame + 1) / fade
                        panel = Image.blend(_previous, panel, fraction ** 2 * (3 - 2 * fraction))
                hero = hero_frame_at(_anim, t, speed=1.0) if _anim.animated else _first
                composited = _sheet.frame(
                    hero,
                    scroll=progress if _scroll_long else 0.0,
                    time_sec=_start + t,
                    shot_progress=min(1.0, (frame + 1) / count),
                    media_panel=panel,
                    window_enter=1.0 if _portrait(_sheet.template) else poster_clip_enter_progress(t, _fps),
                    **_page,
                )
                return np.asarray(composited, dtype=np.uint8)

            clips.append(VideoClip(make_frame, duration=duration).with_fps(fps))
            start_sec += duration
            previous_panel = still.frame(1 - index % 2, sheet.motion_strength) if still is not None else None
            continue

        if _portrait(template):
            # Motion is off. Reuse the exact same pixels from the first frame.
            settled = np.asarray(sheet.frame(first, **page), dtype=np.uint8)
            clips.append(ImageClip(settled, transparent=False, duration=duration).with_fps(fps))
            continue

        hold_sec = duration - enter_sec
        if hold_sec > 0.001:

            def make_enter(t, _hero=first, _sheet=sheet, _fps=fps, _page=page):
                still = _sheet.frame(_hero, window_enter=poster_clip_enter_progress(t, _fps), **_page)
                return np.asarray(still, dtype=np.uint8)

            clips.append(VideoClip(make_enter, duration=enter_sec).with_fps(fps))
            settled = np.asarray(sheet.frame(first, window_enter=1.0, **page), dtype=np.uint8)
            hold = ImageClip(settled, transparent=False, duration=hold_sec)
            hold.fps = fps
            clips.append(hold)
        else:

            def make_short(t, _hero=first, _sheet=sheet, _fps=fps, _page=page):
                still = _sheet.frame(_hero, window_enter=poster_clip_enter_progress(t, _fps), **_page)
                return np.asarray(still, dtype=np.uint8)

            clips.append(VideoClip(make_short, duration=duration).with_fps(fps))
    if not clips:
        return {"success": False, "error": "insufficient_images"}
    resources: list[Any] = list(clips)
    try:
        video = concatenate_videoclips(clips, method="chain").with_fps(fps)
        resources.append(video)
        audio_file = resolve_local_asset_path(bgm_path) if bgm_path else None
        if audio_file is not None and audio_file.is_file():
            audio = AudioFileClip(str(audio_file))
            resources.append(audio)
            volume = _poster_bgm_volume(audio_file, template, float(video.duration))
            fitted = fit_audio_clip_to_duration(audio, float(video.duration), volume=volume)
            if float(video.duration) >= 0.6:
                from moviepy.audio import fx as afx

                fitted = fitted.with_effects([afx.AudioFadeOut(0.3)])
            resources.append(fitted)
            video = video.with_audio(fitted)
            resources.append(video)
        out_dir = get_data_dir() / "videos"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{article_id}_poster.mp4"
        with use_writable_workdir("videos"):
            video.write_videofile(
                str(out_path),
                fps=fps,
                codec="libx264",
                audio_codec="aac",
                preset="veryfast",
                pixel_format="yuv420p",
                ffmpeg_params=["-movflags", "+faststart"],
                logger=None,
            )
        duration = float(video.duration)
    except Exception as exc:
        logger.warning(f"Poster video render failed for {article_id}: {exc}")
        return {"success": False, "error": str(exc)}
    finally:
        for resource in reversed(resources):
            try:
                resource.close()
            except Exception:
                pass
    return {
        "success": True, "video_path": to_data_url_path(_data_rel(out_path)), "duration": duration,
        "background_motion_applied": motion_enabled,
    }
