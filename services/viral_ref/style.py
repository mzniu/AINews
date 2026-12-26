"""Bounded, local measurements. No transcript, frame or model prose in the result."""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from statistics import median

from PIL import Image, ImageStat

from src.utils.paths import resolve_data_path

VISION_FIELDS = {
    "caption_position": ("upper", "middle", "lower", "none"),
    "caption_look": ("plate", "outline", "plain"),
    "framing": ("close", "medium", "wide", "screen"),
}
PRESETS = {"classic": "原有模板", "signal": "蓝调科技", "paper": "浅色专栏", "ember": "暖色聚焦"}
PACE = {"fast": "紧凑", "steady": "平稳", "slow": "舒缓"}
_VISION_LABELS = {
    "upper": "上方字幕", "middle": "中部字幕", "lower": "下方字幕", "none": "未见字幕",
    "plate": "字幕底板", "outline": "描边字", "plain": "普通字",
    "close": "近景", "medium": "中景", "wide": "远景", "screen": "屏幕画面",
}


def describe(style: dict) -> dict[str, str]:
    notes = {}
    picture = [style["aspect"]] if style.get("aspect") else []
    if style.get("frames"):
        tone = {"warm": "偏暖", "cool": "偏冷", "neutral": "中性"}[style["temperature"]]
        picture.extend([f"抽样 {style['frames']} 帧", f"亮度中位数 {style['brightness']:.0%}", tone])
    if picture:
        notes["frames"] = " · ".join(picture)
    if speech := style.get("speech"):
        line = f"约每秒 {speech['units_per_sec']:g} 字（英文按词）"
        if speech["pause_count"]:
            line += f" · {speech['pause_count']} 次间隔 ≥ 0.35 秒，中位 {speech['median_pause_sec']:g} 秒"
        notes["speech"] = line
    hints = [_VISION_LABELS[v] for v in style.get("vision", {}).values() if v in _VISION_LABELS]
    if pace := PACE.get(style.get("pace")):
        hints.append(f"剪辑{pace}")
    if hints:
        notes["inferred"] = " · ".join(hints)
    if name := PRESETS.get(style.get("preset")):
        notes["suggested"] = f"可试用「{name}」，在自媒体 Agent 中调整"
    return notes


def _speech(chunks: list, duration: float) -> dict | None:
    timed = []
    for row in chunks:
        try:
            start, end = float(row["start"]), float(row["end"])
        except (KeyError, TypeError, ValueError):
            continue
        # Whole-transcript fallbacks may have a synthetic 1e9 end time.
        if not 0 <= start < end <= duration + 0.1:
            continue
        units = len(re.findall(r"[\u3400-\u9fff]|[a-zA-Z0-9]+", str(row.get("text") or "")))
        if units:
            timed.append((start, end, units))
    if not timed:
        return None
    active, last = 0.0, 0.0
    pauses = []
    for i, (start, end, _) in enumerate(sorted(timed)):
        if i and start - last >= 0.35:
            pauses.append(start - last)
        active += max(0, end - max(start, last))
        last = max(last, end)
    return {
        "units_per_sec": round(sum(row[2] for row in timed) / active, 1),
        "pause_count": len(pauses), "median_pause_sec": round(median(pauses), 2) if pauses else None,
    }


def _palette(shots: list, folder: Path) -> dict:
    paths = [s["keyframe_rel"] for s in shots if s.get("keyframe_rel")]
    if len(paths) > 12:
        paths = [paths[round(i * (len(paths) - 1) / 11)] for i in range(12)]
    samples = []
    for rel in paths:
        try:
            path = resolve_data_path(rel).resolve()
            if not path.is_relative_to(folder.resolve()) or not path.is_file():
                continue
            with Image.open(path) as image:
                image.thumbnail((96, 96))
                red, green, blue = ImageStat.Stat(image.convert("RGB")).mean
                samples.append((0.299 * red + 0.587 * green + 0.114 * blue, red - blue))
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    if not samples:
        return {"frames": 0, "brightness": None, "temperature": None, "preset": None}
    luma, bias = (median(values) for values in zip(*samples))
    return {
        "frames": len(samples), "brightness": round(luma / 255, 3),
        "temperature": "warm" if bias > 14 else "cool" if bias < -14 else "neutral",
        "preset": "paper" if luma >= 155 else "ember" if bias > 14 else "signal",
    }


def summarize(bp: dict, folder: Path) -> dict:
    shots = bp.get("segments") or []
    width, height = int(bp.get("width") or 0), int(bp.get("height") or 0)
    unit = math.gcd(width, height)
    pace = None
    if len(shots) > 1 and not str(bp.get("analyzer")).startswith(("fixed_chunk", "script")):
        typical = median(float(s["end_sec"]) - float(s["start_sec"]) for s in shots)
        pace = "fast" if typical < 2 else "steady" if typical <= 5 else "slow"
    vision = {}
    for field, choices in VISION_FIELDS.items():
        counts = Counter(s[field] for s in shots if s.get(field) in choices)
        if counts:
            key, votes = counts.most_common(1)[0]
            if votes > sum(counts.values()) / 2:
                vision[field] = key
    return {
        **_palette(shots, folder), "aspect": f"{width // unit}:{height // unit}" if width and height else None,
        "pace": pace, "vision": vision,
        "speech": _speech(bp.get("transcript_chunks") or [], float(bp.get("duration_sec") or 0)),
    }
