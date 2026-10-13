from __future__ import annotations

import re
from typing import Any

STEPS: list[dict[str, Any]] = [
    {"id": "venv", "label": "创建运行环境", "weight": 8},
    {"id": "pip", "label": "升级 pip", "weight": 4},
    {"id": "torch", "label": "安装 PyTorch（CPU）", "weight": 28},
    {"id": "funasr", "label": "安装 FunASR 工具包", "weight": 12},
    {"id": "weights", "label": "下载 Fun-ASR-Nano 权重", "weight": 48},
]

_PCT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:\.\d+)?)%")
_SIZE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)\s*(KB|MB|GB|B)\b",
    re.IGNORECASE,
)
_DOWN_RE = re.compile(r"Downloading\s+(\S+)", re.IGNORECASE)
_COLLECT_RE = re.compile(
    r"^(?:Collecting|Using cached|Requirement already satisfied):\s*(\S+)",
    re.IGNORECASE,
)
_INSTALLING_RE = re.compile(r"Installing collected packages:\s*(.+)", re.IGNORECASE)


def parse_download_line(line: str) -> dict[str, Any]:
    text = (line or "").replace("\r", " ").strip()
    if not text:
        return {}
    out: dict[str, Any] = {}
    m = _PCT_RE.search(text)
    if m:
        pct = min(100.0, max(0.0, float(m.group(1))))
        out["percent"] = pct
    sm = _SIZE_RE.search(text)
    if sm:
        out["have"] = float(sm.group(1))
        out["total"] = float(sm.group(2))
        out["unit"] = sm.group(3).upper()
        if "percent" not in out and out["total"]:
            out["percent"] = min(100.0, out["have"] * 100.0 / out["total"])
    dm = _DOWN_RE.search(text)
    if dm:
        out["filename"] = dm.group(1).rstrip(":")
    cm = _COLLECT_RE.search(text)
    if cm and "filename" not in out:
        name = cm.group(1).rstrip(":")
        out["filename"] = name.split("-")[0] if ".whl" in name else name
        out["detail"] = text[-180:]
    im = _INSTALLING_RE.search(text)
    if im:
        out["detail"] = f"正在安装：{im.group(1).strip()[:120]}"
    if text and not out:
        out["detail"] = text[-180:]
    return out


def overall_percent(step_index: int, within_percent: float) -> int:
    if step_index < 0:
        return 0
    if step_index >= len(STEPS):
        return 100
    done = sum(int(s["weight"]) for s in STEPS[:step_index])
    weight = int(STEPS[step_index]["weight"])
    within = min(100.0, max(0.0, float(within_percent)))
    return min(99 if step_index < len(STEPS) - 1 or within < 100 else 100, int(done + weight * within / 100.0))


def format_size_progress(parsed: dict[str, Any]) -> str:
    if parsed.get("have") is not None and parsed.get("total") is not None:
        unit = parsed.get("unit") or "MB"
        return f"{parsed['have']:.1f} / {parsed['total']:.1f} {unit}"
    if parsed.get("percent") is not None:
        return f"{parsed['percent']:.0f}%"
    return str(parsed.get("filename") or parsed.get("detail") or "")


def step_states(step_index: int) -> list[dict[str, Any]]:
    rows = []
    for i, step in enumerate(STEPS):
        if i < step_index:
            state = "done"
        elif i == step_index:
            state = "active"
        else:
            state = "pending"
        rows.append({"id": step["id"], "label": step["label"], "state": state})
    return rows
