"""Extract the director's user-visible reply from workspace artifacts and DSH logs."""
from __future__ import annotations

import json
import re
from pathlib import Path

from services.copy_agent.session_log import _assistant_text

_REPLY_FILE_MARKERS = ("drafts/reply.txt", "drafts\\reply.txt", "reply.txt")
_HERE_STRING = re.compile(r'@["\']{1,2}(.*?)["\']{1,2}\s*\|\s*Set-Content', re.DOTALL | re.IGNORECASE)
_VALUE_AFTER_REPLY = re.compile(
    r"reply\.txt['\"]?\s+-Value\s+['\"](.+?)['\"]",
    re.IGNORECASE | re.DOTALL,
)


def session_log_text(workspace: Path) -> str:
    chunks: list[str] = []
    seen: set[str] = set()
    candidates = [
        workspace / "session.jsonl",
        workspace / "session" / "session.jsonl",
    ]
    sessions_root = workspace / "session" / "sessions"
    if sessions_root.is_dir():
        for path in sorted(sessions_root.rglob("*.jsonl")):
            candidates.append(path)
    for path in candidates:
        if not path.is_file():
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        chunks.append(path.read_text(encoding="utf-8"))
    return "\n".join(chunks)


def _extract_reply_from_shell_command(command: str) -> str:
    if not command or not any(marker in command for marker in _REPLY_FILE_MARKERS):
        return ""
    match = _HERE_STRING.search(command)
    if match:
        return match.group(1).strip()
    match = _VALUE_AFTER_REPLY.search(command)
    if match:
        return match.group(1).strip().strip("'\"")
    for pattern in (
        r"Set-Content(?:\s+-Encoding\s+\w+)?\s+['\"]?(?:\./)?drafts[/\\]reply\.txt['\"]?\s+-Value\s+['\"](.+?)['\"]",
        r"Set-Content(?:\s+-Encoding\s+\w+)?\s+['\"]?(?:\./)?drafts[/\\]reply\.txt['\"]?\s+-Value\s+(.+)$",
        r'Set-Content[^;\r\n]*reply\.txt[^;\r\n]*?-Value\s+["\'](.+?)["\']',
        r"Out-File[^;\r\n]*reply\.txt[^;\r\n]*?-InputObject\s+['\"](.+?)['\"]",
        r"['\"](.+?)['\"]\s*\|\s*Set-Content[^;\r\n]*reply\.txt",
        r"drafts[/\\]reply\.txt['\"]?\s+['\"](.+?)['\"]",
    ):
        found = re.search(pattern, command, re.IGNORECASE | re.DOTALL)
        if found:
            return found.group(1).strip()
    return ""


def _extract_reply_from_tool_arguments(raw: str) -> str:
    if not raw:
        return ""
    command = raw
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        text = str(payload.get("text") or "").strip()
        if text:
            return text
        if payload.get("command"):
            command = str(payload["command"])
    return _extract_reply_from_shell_command(command)


def _extract_reply_from_named_tool(name: str, raw: str) -> str:
    tool = (name or "").strip().lower()
    if tool in ("reply_to_user", "reply_to_user_tool"):
        return _extract_reply_from_tool_arguments(raw)
    if tool in ("pwsh", "bash", "shell", "terminal"):
        return _extract_reply_from_tool_arguments(raw)
    return ""


def _assistant_visible_text(data: dict) -> str:
    message = data.get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text" and block.get("text"):
            parts.append(str(block["text"]))
    return "\n".join(parts).strip()


def _event_turn(event: dict) -> int | None:
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    turn = data.get("turn")
    return turn if isinstance(turn, int) else None


def _tool_call_id(event: dict) -> str:
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    for key in ("callId", "toolCallId"):
        value = data.get(key) or message.get(key)
        if value:
            return str(value)
    source = message.get("source") if isinstance(message.get("source"), dict) else {}
    return str(source.get("callId") or "")


def _tool_failed(event: dict) -> bool:
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if data.get("error"):
        return True
    message = data.get("message") if isinstance(data.get("message"), dict) else {}
    return bool(message.get("isError"))


def reply_from_session_log(log_text: str) -> str:
    events: list[dict] = []
    latest = 0
    for line in (log_text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        events.append(event)
        turn = _event_turn(event)
        if turn is not None and turn > latest:
            latest = turn
    failed_calls: set[str] = set()
    for event in events:
        turn = _event_turn(event)
        if latest > 0 and turn not in (None, latest):
            continue
        if str(event.get("type") or "") == "tool/result" and _tool_failed(event):
            call_id = _tool_call_id(event)
            if call_id:
                failed_calls.add(call_id)
    last_shell = ""
    last_model = ""
    for event in events:
        turn = _event_turn(event)
        if latest > 0 and turn not in (None, latest):
            continue
        event_type = str(event.get("type") or "")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if event_type == "assistant/message":
            text = _assistant_visible_text(data)
            if text:
                last_model = text
            legacy = _assistant_text(data)
            if legacy:
                last_model = legacy
            message = data.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, list):
                    for block in content:
                        if not isinstance(block, dict) or block.get("type") != "tool-call":
                            continue
                        if str(block.get("id") or "") in failed_calls:
                            continue
                        extracted = _extract_reply_from_named_tool(
                            str(block.get("name") or ""),
                            str(block.get("arguments") or ""),
                        )
                        if extracted:
                            last_shell = extracted
        elif event_type == "tool/call":
            if _tool_call_id(event) in failed_calls:
                continue
            extracted = _extract_reply_from_named_tool(
                str(data.get("name") or data.get("toolName") or ""),
                str(data.get("arguments") or data.get("input") or ""),
            )
            if extracted:
                last_shell = extracted
        elif event_type == "tool/result" and not _tool_failed(event):
            extracted = _extract_reply_from_named_tool(
                str(data.get("name") or data.get("toolName") or ""),
                str(data.get("result") or data.get("output") or data.get("content") or ""),
            )
            if extracted:
                last_shell = extracted
    return last_shell or last_model


def read_director_reply(workspace: Path) -> str:
    reply_path = workspace / "drafts" / "reply.txt"
    if reply_path.is_file():
        text = reply_path.read_text(encoding="utf-8-sig").strip()
        if text:
            return text
    return reply_from_session_log(session_log_text(workspace))
