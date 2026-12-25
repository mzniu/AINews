"""Render one short portrait animation and attach it to a spoken line."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from services.premium_video.plan import extract_numbers

_KINDS = {"number", "chart", "mechanism", "compare", "timeline", "quote", "list"}
_PROVIDERS = {"huashu", "remotion"}
_REMOTION_TEMPLATE = {
    "number": "kinetic_counter",
    "chart": "compare",
    "compare": "compare",
    "quote": "quote",
    "timeline": "timeline",
    "list": "list",
    "mechanism": "list",
}
_ICONS = {"chart", "gear", "check", "bulb", "network", "stack", "target", "clock", "doc", "screen"}
_MAX_TEXT = 14


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _text(value) -> str:
    return str(value or "").strip()


def _num(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return str(value)


def motion_dir(job_id: str) -> Path:
    from src.utils.paths import get_data_dir

    folder = get_data_dir() / "premium-videos" / str(job_id) / "motion"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def motion_file(job_id: str, line_id: str) -> Path:
    return motion_dir(job_id) / f"{line_id}.mp4"


def huashu_engine_candidates() -> list[Path]:
    from src.utils.paths import get_data_dir, get_resource_dir

    resource = get_resource_dir()
    candidates = [
        get_data_dir() / "third_party" / "huashu-art-motion",
        resource / "third_party" / "huashu-art-motion",
        resource.parent / "third_party" / "huashu-art-motion",
    ]
    seen: set[str] = set()
    unique: list[Path] = []
    for root in candidates:
        key = str(root.resolve()) if root.exists() else str(root)
        if key in seen:
            continue
        seen.add(key)
        unique.append(root)
    return unique


def resolve_huashu_engine_root() -> Path | None:
    marker = Path("scripts") / "engine" / "render.py"
    for root in huashu_engine_candidates():
        if (root / marker).is_file():
            return root
    return None


def engine_root() -> Path:
    resolved = resolve_huashu_engine_root()
    if resolved is not None:
        return resolved
    from src.utils.paths import get_data_dir

    return get_data_dir() / "third_party" / "huashu-art-motion"


def _duration(raw) -> tuple[float, str]:
    try:
        value = float(raw if raw not in (None, "") else 5)
    except (TypeError, ValueError):
        return 0, "动画时长要写成秒数。"
    if value < 3 or value > 8:
        return 0, "一小段动画要在 3 到 8 秒之间。"
    return value, ""


def _too_long(label: str, value: str) -> str:
    if len(value) > _MAX_TEXT:
        return f"{label}超过 {_MAX_TEXT} 个字。"
    return ""


def _shown_numbers(*parts: str) -> list[str]:
    found = []
    for number in extract_numbers(" ".join(parts)):
        if number not in found:
            found.append(number)
    return found


def _number_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    label = _text(block.get("label") or block.get("text"))
    suffix = _text(block.get("suffix"))
    error = _too_long("数字旁边的字", label) or _too_long("单位", suffix)
    if error:
        return {}, "", error
    if not label:
        return {}, "", "数字动画要写一句旁边的字。"
    try:
        value = float(block.get("value"))
    except (TypeError, ValueError):
        return {}, "", "数字动画要有一个数值。"
    decimals = block.get("decimals")
    try:
        places = int(decimals if decimals is not None else (0 if float(value).is_integer() else 1))
    except (TypeError, ValueError):
        places = 0
    places = max(0, min(places, 2))
    spec = {
        "grammar": "y5_kinetic_type",
        "duration": duration,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "theme": "ink",
        "cues": [{
            "at": 0.6,
            "kind": "number",
            "sub": label,
            "data": {"value": value, "decimals": places, "suffix": suffix},
        }],
    }
    shown = f"{label} {_num(value)} {suffix}"
    return spec, shown, ""


def _chart_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    title = _text(block.get("title"))
    unit = _text(block.get("unit"))
    source = _text(block.get("source") or "来源：正文")
    error = _too_long("图表标题", title) or _too_long("图表单位", unit)
    if error:
        return {}, "", error
    if not title:
        return {}, "", "图表要有标题。"
    series = []
    for item in block.get("series") or []:
        if not isinstance(item, dict):
            continue
        label = _text(item.get("label"))
        if not label:
            continue
        long = _too_long("柱子的名字", label)
        if long:
            return {}, "", long
        try:
            value = float(item.get("value"))
        except (TypeError, ValueError):
            return {}, "", "每一根柱子都要有数值。"
        series.append({"label": label, "value": value})
    if not 2 <= len(series) <= 5:
        return {}, "", "图表要有 2 到 5 根柱子。"
    highlight = block.get("highlight") if isinstance(block.get("highlight"), dict) else {}
    try:
        index = int(highlight.get("index") if highlight.get("index") is not None else 0)
    except (TypeError, ValueError):
        index = 0
    if index < 0 or index >= len(series):
        return {}, "", "要标出的那根柱子不在图里。"
    callout = _text(highlight.get("text") or series[index]["label"])
    error = _too_long("标注", callout)
    if error:
        return {}, "", error
    spec = {
        "grammar": "t3_finance_chart",
        "duration": duration,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "theme": "ink",
        "data": {
            "title": title,
            "unit": unit,
            "source": source,
            "chart": "bar",
            "series": series,
            "highlight": {"index": index, "text": callout},
        },
        "cues": [
            {"at": 0.4, "kind": "bar"},
            {"at": max(2.2, duration - 1.6), "kind": "highlight", "data": {"index": index}, "text": callout},
        ],
    }
    shown = " ".join([title, unit, source, callout] + [f"{row['label']} {_num(row['value'])}" for row in series])
    return spec, shown, ""


def _compare_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    title = _text(block.get("title"))
    unit = _text(block.get("unit"))
    left = block.get("left") if isinstance(block.get("left"), dict) else {}
    right = block.get("right") if isinstance(block.get("right"), dict) else {}
    left_label = _text(left.get("label"))
    right_label = _text(right.get("label"))
    for label, name in ((left_label, "左侧"), (right_label, "右侧")):
        err = _too_long(f"{name}名称", label)
        if err:
            return {}, "", err
    if not left_label or not right_label:
        return {}, "", "对照要写清左右两边的名称。"
    try:
        left_value = float(left.get("value"))
        right_value = float(right.get("value"))
    except (TypeError, ValueError):
        return {}, "", "对照两边都要有数值。"
    highlight = _text(block.get("highlight") or "left").lower()
    if highlight not in {"left", "right"}:
        highlight = "left"
    highlight_index = 0 if highlight == "left" else 1
    callout = _text(block.get("callout") or (left_label if highlight_index == 0 else right_label))
    error = _too_long("标注", callout)
    if error:
        return {}, "", error
    chart = {
        "title": title or "对照",
        "unit": unit,
        "series": [
            {"label": left_label, "value": left_value},
            {"label": right_label, "value": right_value},
        ],
        "highlight": {"index": highlight_index, "text": callout},
    }
    return _chart_spec(chart, duration)


def _timeline_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    title = _text(block.get("title"))
    error = _too_long("时间线标题", title)
    if error:
        return {}, "", error
    events = []
    for item in block.get("events") or []:
        if not isinstance(item, dict):
            continue
        when = _text(item.get("when"))
        text = _text(item.get("text"))
        if not text:
            continue
        error = _too_long("节点说明", text) or _too_long("节点时间", when)
        if error:
            return {}, "", error
        label = f"{when} {text}".strip() if when else text
        events.append({"when": when, "text": text, "label": label[: _MAX_TEXT]})
    if not 2 <= len(events) <= 4:
        return {}, "", "时间线要有 2 到 4 个节点。"
    gap = max(0.8, (duration - 1.2) / len(events))
    cues = []
    for index, row in enumerate(events):
        at = 0.5 + index * gap
        kind = "highlight" if index == len(events) - 1 else "point"
        cues.append({"at": at, "kind": kind, "text": row["label"]})
    spec = {
        "grammar": "y3_whiteboard",
        "duration": duration,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "theme": "ink",
        "cues": cues,
        "data": {"title": title or "时间线"},
    }
    shown = " ".join(row["label"] for row in events)
    if title:
        shown = f"{title} {shown}"
    return spec, shown, ""


def _quote_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    text = _text(block.get("text"))
    source = _text(block.get("source"))
    if not text:
        return {}, "", "金句动画要写引文。"
    if len(text) > 28:
        return {}, "", "金句引文一共不超过 28 个字（本地引擎）。更长请用 provider=remotion。"
    error = _too_long("来源", source)
    if error:
        return {}, "", error
    lines = [text[:_MAX_TEXT]]
    if len(text) > _MAX_TEXT:
        lines.append(text[_MAX_TEXT : _MAX_TEXT * 2])
    cues = [
        {"at": 0.5, "kind": "draw", "text": lines[0], "data": {"icon": "doc"}},
    ]
    if len(lines) > 1:
        cues.append({"at": 1.7, "kind": "draw", "text": lines[1], "data": {"icon": "doc"}})
    if source:
        cues.append(
            {
                "at": min(duration - 0.8, 3.2),
                "kind": "highlight",
                "text": source[:_MAX_TEXT],
            }
        )
    spec = {
        "grammar": "y3_whiteboard",
        "duration": duration,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "theme": "ink",
        "cues": cues,
    }
    shown = f"{text} {source}".strip()
    return spec, shown, ""


def _list_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    title = _text(block.get("title"))
    error = _too_long("清单标题", title)
    if error:
        return {}, "", error
    items = []
    icons = ("check", "target", "chart", "bulb")
    for item in block.get("items") or []:
        row = _text(item)
        if not row:
            continue
        err = _too_long("清单条目", row)
        if err:
            return {}, "", err
        items.append(row)
    if not 2 <= len(items) <= 4:
        return {}, "", "清单要有 2 到 4 条。"
    cues = []
    for index, row in enumerate(items):
        cues.append(
            {
                "at": 0.4 + index * 1.5,
                "kind": "draw",
                "text": row,
                "data": {"icon": icons[index % len(icons)]},
            }
        )
    spec = {
        "grammar": "y3_whiteboard",
        "duration": duration,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "theme": "ink",
        "cues": cues,
        "data": {"title": title or "要点"},
    }
    shown = " ".join(items)
    if title:
        shown = f"{title} {shown}"
    return spec, shown, ""


def _mechanism_spec(payload: dict, duration: float) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    steps = []
    for item in block.get("steps") or []:
        if isinstance(item, str):
            item = {"text": item, "icon": "gear"}
        if not isinstance(item, dict):
            continue
        text = _text(item.get("text"))
        icon = _text(item.get("icon") or "gear")
        if not text:
            continue
        error = _too_long("机制上的字", text)
        if error:
            return {}, "", error
        if icon not in _ICONS:
            return {}, "", "机制图标只能是 chart、gear、check、bulb、network、stack、target、clock、doc、screen。"
        steps.append({"text": text, "icon": icon})
    if not 2 <= len(steps) <= 3:
        return {}, "", "机制动画要有 2 到 3 步。"
    cues = [{"at": 0, "kind": "draw", "text": steps[0]["text"], "data": {"icon": steps[0]["icon"]}}]
    if len(steps) == 3:
        cues.append({"at": 1.5, "kind": "point", "text": steps[1]["text"]})
        cues.append({"at": 3.0, "kind": "draw", "text": steps[2]["text"], "data": {"icon": steps[2]["icon"]}})
    else:
        cues.append({"at": 1.8, "kind": "draw", "text": steps[1]["text"], "data": {"icon": steps[1]["icon"]}})
    cues.append({"at": min(duration - 0.8, cues[-1]["at"] + 1.4), "kind": "highlight", "data": {"target": "draw", "index": 0}})
    spec = {
        "grammar": "y3_whiteboard",
        "duration": duration,
        "fps": 30,
        "width": 1080,
        "height": 1920,
        "theme": "ink",
        "cues": cues,
    }
    return spec, " ".join(step["text"] for step in steps), ""


def build_spec(params: dict | None) -> tuple[dict, str, str]:
    params = params or {}
    kind = _text(params.get("kind"))
    if kind not in _KINDS:
        return {}, "", "小动画类型不支持。可用 number、chart、mechanism、compare、timeline、quote、list。"
    duration, error = _duration(params.get("duration"))
    if error:
        return {}, "", error
    if kind == "number":
        return _number_spec(params.get("number"), duration)
    if kind == "chart":
        return _chart_spec(params.get("chart"), duration)
    if kind == "compare":
        return _compare_spec(params.get("compare"), duration)
    if kind == "timeline":
        return _timeline_spec(params.get("timeline"), duration)
    if kind == "quote":
        return _quote_spec(params.get("quote"), duration)
    if kind == "list":
        return _list_spec(params.get("list"), duration)
    return _mechanism_spec(params.get("mechanism"), duration)


def _remotion_quote_validate(payload: dict) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    text = _text(block.get("text"))
    source = _text(block.get("source"))
    if not text:
        return {}, "", "金句动画要写引文。"
    if len(text) > 80:
        return {}, "", "金句引文不超过 80 个字。"
    error = _too_long("来源", source)
    if error:
        return {}, "", error
    return {"text": text, "source": source}, text + (" " + source if source else ""), ""


def _remotion_list_validate(payload: dict) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    title = _text(block.get("title"))
    error = _too_long("清单标题", title)
    if error:
        return {}, "", error
    items = []
    for item in block.get("items") or []:
        row = _text(item)
        if not row:
            continue
        err = _too_long("清单条目", row)
        if err:
            return {}, "", err
        items.append(row)
    if not 2 <= len(items) <= 4:
        return {}, "", "清单要有 2 到 4 条。"
    shown = " ".join(items)
    return {"title": title, "items": items}, (title + " " + shown).strip() if title else shown, ""


def _remotion_timeline_validate(payload: dict) -> tuple[dict, str, str]:
    block = payload if isinstance(payload, dict) else {}
    title = _text(block.get("title"))
    error = _too_long("时间线标题", title)
    if error:
        return {}, "", error
    events = []
    for item in block.get("events") or []:
        if not isinstance(item, dict):
            continue
        when = _text(item.get("when"))
        text = _text(item.get("text"))
        if not text:
            continue
        err = _too_long("节点说明", text) or _too_long("节点时间", when)
        if err:
            return {}, "", err
        events.append({"when": when, "text": text})
    if not 2 <= len(events) <= 4:
        return {}, "", "时间线要有 2 到 4 个节点。"
    shown = " ".join(
        f"{row.get('when') or ''} {row['text']}".strip() for row in events
    )
    return {"title": title, "events": events}, (title + " " + shown).strip() if title else shown, ""


def build_remotion_props(params: dict | None) -> tuple[dict, str, str]:
    params = params or {}
    kind = _text(params.get("kind"))
    if kind not in _KINDS:
        return {}, "", "小动画类型不支持。"
    duration, error = _duration(params.get("duration"))
    if error:
        return {}, "", error
    template = _text(params.get("template")) or _REMOTION_TEMPLATE.get(kind, "")
    if not template:
        return {}, "", "这个类型还不能用 Remotion 小模板。"
    props: dict = {"template": template, "durationSec": duration}
    shown = ""
    if template == "kinetic_counter":
        spec, shown, error = _number_spec(params.get("number"), duration)
        if error:
            return {}, "", error
        block = params.get("number") if isinstance(params.get("number"), dict) else {}
        props["kinetic_counter"] = {
            "label": _text(block.get("label")),
            "value": float(block.get("value")),
            "suffix": _text(block.get("suffix")),
            "decimals": int(block.get("decimals") or 0),
        }
    elif template == "compare":
        if kind == "chart":
            _, shown, error = _chart_spec(params.get("chart"), duration)
            if error:
                return {}, "", error
            chart = params.get("chart") if isinstance(params.get("chart"), dict) else {}
            series = chart.get("series") or []
            if len(series) < 2:
                return {}, "", "Remotion 对照图至少需要两组数。"
            props["compare"] = {
                "title": _text(chart.get("title")),
                "unit": _text(chart.get("unit")),
                "left": {"label": _text(series[0].get("label")), "value": float(series[0].get("value"))},
                "right": {"label": _text(series[1].get("label")), "value": float(series[1].get("value"))},
                "highlight": "left",
            }
            highlight = chart.get("highlight") if isinstance(chart.get("highlight"), dict) else {}
            try:
                index = int(highlight.get("index") or 0)
            except (TypeError, ValueError):
                index = 0
            props["compare"]["highlight"] = "right" if index == 1 else "left"
        else:
            _, shown, error = _compare_spec(params.get("compare"), duration)
            if error:
                return {}, "", error
            block = params.get("compare") if isinstance(params.get("compare"), dict) else {}
            left = block.get("left") if isinstance(block.get("left"), dict) else {}
            right = block.get("right") if isinstance(block.get("right"), dict) else {}
            props["compare"] = {
                "title": _text(block.get("title")),
                "unit": _text(block.get("unit")),
                "left": {"label": _text(left.get("label")), "value": float(left.get("value"))},
                "right": {"label": _text(right.get("label")), "value": float(right.get("value"))},
                "highlight": _text(block.get("highlight") or "left").lower() or "left",
            }
    elif template == "quote":
        block, shown, error = _remotion_quote_validate(params.get("quote"))
        if error:
            return {}, "", error
        props["quote"] = block
    elif template == "timeline":
        block, shown, error = _remotion_timeline_validate(params.get("timeline"))
        if error:
            return {}, "", error
        props["timeline"] = block
    elif template == "list":
        block, shown, error = _remotion_list_validate(params.get("list"))
        if error:
            return {}, "", error
        props["list"] = block
    else:
        return {}, "", f"未知 Remotion 模板：{template}"
    return props, shown, ""


def render_remotion_micro(props: dict, out: Path, job_id: str) -> str:
    import os
    import tempfile

    from services.premium_video.render_props import _project_dir, _render_failure
    from services.premium_video.remotion_workspace import remotion_cli_argv, sync_motion_micro

    try:
        project = _project_dir(job_id or None)
    except RuntimeError as exc:
        return str(exc)
    sync_motion_micro(project)
    out.parent.mkdir(parents=True, exist_ok=True)
    props_path = Path(tempfile.mkdtemp()) / "motion-micro-props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    cli = remotion_cli_argv(project)
    env = os.environ.copy()
    env["PATH"] = str(Path(cli[0]).parent) + os.pathsep + env.get("PATH", "")
    env.setdefault(
        "REMOTION_CHROME_ARGS",
        "--no-sandbox --disable-setuid-sandbox --disable-dev-shm-usage",
    )
    from services.premium_video.render_props import _relax_browser_launch

    _relax_browser_launch(project)
    result = subprocess.run(
        [
            *cli,
            "render",
            "src/index.ts",
            "MotionMicro",
            str(out),
            f"--props={props_path}",
            "--codec=h264",
        ],
        cwd=str(project),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
        check=False,
    )
    if result.returncode != 0 or not out.is_file():
        return _render_failure(result.stderr, result.stdout)
    return ""


def retain_motion(plan: dict, previous: dict) -> dict:
    old_lines = previous.get("lines") if isinstance(previous.get("lines"), list) else []
    previous_by_id = {
        str(line.get("id") or ""): line
        for line in old_lines
        if isinstance(line, dict) and line.get("id")
    }
    lines = plan.get("lines") if isinstance(plan.get("lines"), list) else None
    if lines is None:
        return plan
    kept_lines = []
    changed = False
    for line in lines:
        if not isinstance(line, dict):
            kept_lines.append(line)
            continue
        visual = line.get("visual") if isinstance(line.get("visual"), dict) else {}
        previous_line = previous_by_id.get(str(line.get("id") or ""))
        previous_visual = previous_line.get("visual") if isinstance(previous_line, dict) and isinstance(previous_line.get("visual"), dict) else {}
        if previous_visual.get("type") == "motion" and visual.get("type") not in {"image", "card", "avatar", "motion"}:
            kept = dict(line)
            kept["visual"] = dict(previous_visual)
            kept_lines.append(kept)
            changed = True
        else:
            kept_lines.append(line)
    if not changed:
        return plan
    kept_plan = dict(plan)
    kept_plan["lines"] = kept_lines
    return kept_plan


def _article_text(session, job) -> str:
    if session is None:
        return ""
    from services.premium_video.playbook_choice import material_for_ranking

    title, content = material_for_ranking(session, job)
    return f"{title}\n{content}".strip()


def _python_for_render() -> str:
    return sys.executable


def render_spec(spec: dict, out: Path) -> str:
    root = resolve_huashu_engine_root()
    script = (root / "scripts" / "engine" / "render.py") if root else None
    if script is None or not script.is_file():
        return "小动画引擎还没装上。请重装桌面版，或把 huashu-art-motion 放到数据目录 third_party 下。"
    out.parent.mkdir(parents=True, exist_ok=True)
    spec_path = out.with_suffix(".json")
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    command = [
        _python_for_render(),
        str(script),
        "--spec",
        str(spec_path),
        "--width",
        "1080",
        "--height",
        "1920",
        "--out",
        str(out),
    ]
    try:
        result = subprocess.run(
            command,
            cwd=str(script.parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=240,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"小动画没有渲出来：{exc}"
    if result.returncode != 0 or not out.is_file():
        tail = " ".join(part.strip() for part in f"{result.stderr}\n{result.stdout}".splitlines() if part.strip())
        return f"小动画没有渲出来：{tail[-240:] or '渲染器没有写出视频。'}"
    return ""


def insert_motion(session, job, params: dict | None, *, source_text: str = "", render=None) -> dict:
    from services.premium_video.jobs import loaded_article_text
    from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE

    params = params or {}
    line_id = _text(params.get("line_id"))
    plan = _load(getattr(job, "plan_json", None))
    digital_news = plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE
    provider = _text(params.get("provider") or ("remotion" if digital_news else "huashu"))
    if provider not in _PROVIDERS:
        return {"ok": False, "note": "provider 只能是 huashu 或 remotion。"}
    lines = [line for line in plan.get("lines") or [] if isinstance(line, dict)]
    target = next((line for line in lines if str(line.get("id") or "") == line_id), None)
    if target is None:
        return {"ok": False, "note": "计划里没有这句口播。"}
    if target.get("on_camera") and not digital_news:
        return {"ok": False, "note": "出镜的那一句继续用数字人。"}
    if digital_news and (target.get("chapter") == "evidence" or target.get("evidence_asset_id")):
        return {"ok": False, "note": "保留这一句关联的证据图片，请给无图镜头做动画。"}
    source = source_text.strip()
    if not source and digital_news:
        sources = loaded_article_text(_load(getattr(job, "materials_json", None)))
        source = sources.get(str(target.get("source_article_id") or "")) or ""
    elif not source:
        source = _article_text(session, job)
    kind = _text(params.get("kind"))
    if provider == "remotion":
        remotion_props, shown, error = build_remotion_props(params)
        if error:
            return {"ok": False, "note": error}
        if not source:
            return {"ok": False, "note": "还没有来源正文。先装入文章再做小动画。"}
        missing = [number for number in _shown_numbers(shown) if number not in source]
        if missing:
            return {"ok": False, "note": f"这些数字不在来源正文里：{'、'.join(missing[:6])}。"}
        destination = motion_file(str(job.id), line_id)

        def run_remotion(_spec, dest: Path) -> str:
            return render_remotion_micro(remotion_props, dest, str(job.id))

        renderer = render or run_remotion
        failure = renderer({}, destination)
        template = remotion_props.get("template") or kind
        provider_note = "Remotion"
    else:
        spec, shown, error = build_spec(params)
        if error:
            return {"ok": False, "note": error}
        if not source:
            return {"ok": False, "note": "还没有来源正文。先装入文章再做小动画。"}
        missing = [number for number in _shown_numbers(shown) if number not in source]
        if missing:
            return {"ok": False, "note": f"这些数字不在来源正文里：{'、'.join(missing[:6])}。"}
        destination = motion_file(str(job.id), line_id)
        renderer = render or render_spec
        failure = renderer(spec, destination)
        template = kind
        provider_note = "本地"
    if failure:
        return {"ok": False, "note": failure}
    if not destination.is_file():
        return {"ok": False, "note": "小动画没有写出视频。"}
    visual = {
        "type": "motion",
        "kind": kind,
        "provider": provider,
        "template": _text(params.get("template")) or _REMOTION_TEMPLATE.get(kind, ""),
        "motion_id": line_id,
        "caption": shown,
        "duration": _duration(params.get("duration"))[0],
    }
    target["visual"] = visual
    plan["lines"] = lines
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
    return {
        "ok": True,
        "note": (
            f"这一句已嵌上一段{kind}小动画（{provider_note}）。"
            f"口播还是原来的声音。文件在 {destination}。"
        ),
    }
