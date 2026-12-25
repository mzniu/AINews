"""Live status for the director turn that is already running."""
from __future__ import annotations

import json
import os
from pathlib import Path

_TOOL_LABELS = {
    "reply_to_user": "正在写回复",
    "read_plan": "正在读计划",
    "update_plan": "正在改计划",
    "list_material_images": "正在看配图",
    "premium_search_images": "正在检索素材库",
    "search_images": "正在检索素材库",
    "premium_remove_watermark": "正在去掉水印",
    "remove_watermark": "正在去掉水印",
    "list_directory": "正在列目录",
    "read_text_file": "正在读资料",
    "write_text_file": "正在写文件",
    "enqueue_skills": "正在排队技能",
    "premium_describe_images": "正在分析配图",
    "premium_narrate": "正在配音",
    "premium_avatar": "正在做数字人",
    "premium_render": "正在出片",
    "premium_select_playbook": "正在选择打法",
    "select_playbook": "正在选择打法",
    "premium_select_effects": "正在选择特效",
    "select_effects": "正在选择特效",
    "premium_review_frames": "正在抽帧看效果",
    "review_frames": "正在抽帧看效果",
    "premium_look_review_frame": "正在用视觉模型看抽帧",
    "look_review_frame": "正在用视觉模型看抽帧",
    "premium_write_copy": "正在写多平台文案",
    "write_copy": "正在写多平台文案",
    "premium_insert_motion": "正在做小动画",
    "insert_motion": "正在做小动画",
    "premium_create_publish_job": "正在创建发布任务",
    "create_publish": "正在创建发布任务",
    "premium_studio": "正在做演播室",
    "premium_remotion_add": "正在装扩展",
    "pwsh": "正在执行命令",
    "read_image": "正在读图片",
    "working_directory": "正在切换目录",
}


_HIDDEN_TOOLS = {"reply_to_user", "reply_to_user_tool"}
_COMMAND_TOOLS = {"pwsh", "bash", "shell", "terminal"}
_PATH_TOOLS = {"read_text_file", "write_text_file", "list_directory", "read_image", "working_directory"}
_QUERY_TOOLS = {"premium_search_images", "search_images"}
_INPUT_LIMIT = 500
_OUTPUT_LIMIT = 1600


def tool_status(name: str) -> str:
    cleaned = (name or "").strip()
    if not cleaned:
        return ""
    return _TOOL_LABELS.get(cleaned) or f"正在调用 {cleaned}"


def _clip(text: str, limit: int) -> str:
    cleaned = str(text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit].rstrip() + "\n…"


def _argument_payload(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        payload = json.loads(str(raw or ""))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _tool_input(name: str, raw) -> str:
    payload = _argument_payload(raw)
    if name in _COMMAND_TOOLS:
        return _clip(str(payload.get("command") or payload.get("cmd") or raw or ""), _INPUT_LIMIT)
    if name in _PATH_TOOLS:
        return _clip(str(payload.get("path") or ""), _INPUT_LIMIT)
    if name in _QUERY_TOOLS:
        return _clip(str(payload.get("query") or ""), _INPUT_LIMIT)
    if name in {"read_plan", "update_plan", "list_material_images"}:
        return ""
    if not payload:
        return _clip(str(raw or ""), _INPUT_LIMIT)
    brief = {
        key: value
        for key, value in payload.items()
        if key not in {"text", "content", "body", "plan", "command"} and not isinstance(value, (dict, list))
    }
    if not brief:
        return ""
    return _clip(json.dumps(brief, ensure_ascii=False), _INPUT_LIMIT)


def _result_text(data: dict) -> str:
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    content = message.get("content")
    parts: list[str] = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("text"):
                parts.append(str(block["text"]))
    if parts:
        return "\n".join(parts)
    for key in ("result", "output", "content", "error"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    error = message.get("error")
    return str(error) if error else ""


def _result_failed(data: dict) -> bool:
    if data.get("error"):
        return True
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    return bool(message.get("isError"))


def _call_id(data: dict) -> str:
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    source = message.get("source") if isinstance(message.get("source"), dict) else {}
    for value in (data.get("callId"), data.get("toolCallId"), message.get("toolCallId"), source.get("callId")):
        if value:
            return str(value)
    return ""


def _step_title(name: str, state: str) -> str:
    label = tool_status(name)
    if state == "running" or not label.startswith("正在"):
        return label if state == "running" else (f"{label}失败" if state == "error" else label)
    done = "已" + label[2:]
    return f"{done}失败" if state == "error" else done


def _remember_call(steps: list[dict], by_id: dict[str, dict], call_id: str, name: str, raw) -> dict | None:
    cleaned = (name or "").strip()
    if not cleaned or cleaned in _HIDDEN_TOOLS:
        return None
    step = by_id.get(call_id) if call_id else None
    if step is None and not call_id:
        for item in reversed(steps):
            if item["name"] == cleaned and item["state"] == "running":
                step = item
                break
    if step is None:
        step = {"name": cleaned, "state": "running", "input": "", "output": ""}
        steps.append(step)
        if call_id:
            by_id[call_id] = step
    incoming = _tool_input(cleaned, raw)
    if incoming and not step["input"]:
        step["input"] = incoming
    step["title"] = _step_title(cleaned, step["state"])
    return step


def activity_steps(log_text: str) -> list[dict]:
    """Tools and commands from the newest turn, with the command and its output."""
    events: list[dict] = []
    latest = 0
    for line in (log_text or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        events.append(event)
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        turn = data.get("turn")
        if isinstance(turn, int) and turn > latest:
            latest = turn
    steps: list[dict] = []
    by_id: dict[str, dict] = {}
    for event in events:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        turn = data.get("turn")
        if latest and turn not in (None, latest):
            continue
        event_type = str(event.get("type") or "")
        if event_type == "assistant/message":
            message = data.get("message") if isinstance(data.get("message"), dict) else {}
            content = message.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool-call":
                    continue
                _remember_call(steps, by_id, str(block.get("id") or ""), str(block.get("name") or ""), block.get("arguments"))
        elif event_type == "tool/call":
            _remember_call(
                steps,
                by_id,
                _call_id(data),
                str(data.get("name") or data.get("toolName") or ""),
                data.get("arguments") if data.get("arguments") is not None else data.get("input"),
            )
        elif event_type == "tool/result":
            step = by_id.get(_call_id(data))
            if step is None:
                step = _remember_call(steps, by_id, _call_id(data), str(data.get("name") or data.get("toolName") or ""), "")
            if step is None:
                continue
            step["state"] = "error" if _result_failed(data) else "done"
            step["output"] = _clip(_result_text(data), _OUTPUT_LIMIT)
            step["title"] = _step_title(step["name"], step["state"])
    return steps


def activity_label(log_text: str) -> str:
    """Label for the newest turn. Empty means the model is between tool calls."""
    events: list[dict] = []
    latest = 0
    for line in (log_text or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        events.append(event)
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        turn = data.get("turn")
        if isinstance(turn, int) and turn > latest:
            latest = turn
    pending = ""
    for event in events:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        turn = data.get("turn")
        if latest and turn not in (None, latest):
            continue
        event_type = str(event.get("type") or "")
        if event_type == "turn/start":
            pending = ""
        elif event_type == "tool/call":
            pending = str(data.get("name") or data.get("toolName") or pending)
        elif event_type == "tool/result":
            pending = ""
        elif event_type == "assistant/message":
            names = _assistant_tool_names(data)
            pending = names[-1] if names else ""
    return tool_status(pending)


def session_log_tail(job_id: str, limit: int = 200_000) -> str:
    appdata = os.environ.get("APPDATA") or str(Path.home() / ".local" / "share")
    sessions = Path(appdata) / "AINews" / "premium-director" / str(job_id) / "sessions"
    if not sessions.is_dir():
        return ""
    files = [path for path in sessions.rglob("session.v4.jsonl") if path.is_file()]
    if not files:
        return ""
    latest = max(files, key=lambda path: path.stat().st_mtime)
    raw = latest.read_bytes()[-limit:]
    text = raw.decode("utf-8", "replace")
    if raw and not text.startswith("{"):
        cut = text.find("\n")
        text = text[cut + 1:] if cut >= 0 else ""
    return text


def _assistant_tool_names(data: dict) -> list[str]:
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    content = message.get("content")
    if not isinstance(content, list):
        return []
    names: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "tool-call" and block.get("name"):
            names.append(str(block["name"]))
    return names
