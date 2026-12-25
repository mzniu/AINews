"""Repair UTF-8 text that was mis-decoded as Latin-1 in streamed tool JSON."""
from __future__ import annotations


def _cjk_count(text: str) -> int:
    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")


def _looks_mojibake(text: str) -> bool:
    if not text:
        return False
    if _cjk_count(text) > 0:
        return False
    return any(ord(ch) > 0x7F for ch in text)


def _prefer_repair(original: str, candidate: str) -> str:
    if not candidate or candidate == original:
        return original
    orig_cjk = _cjk_count(original)
    cand_cjk = _cjk_count(candidate)
    if cand_cjk > orig_cjk:
        return candidate
    if orig_cjk == 0 and cand_cjk > 0:
        return candidate
    return original


def repair_utf8_mojibake(text: str) -> str:
    if not text or not isinstance(text, str):
        return text
    if not _looks_mojibake(text) and _cjk_count(text) > 0:
        return text
    try:
        raw = text.encode("latin-1")
    except UnicodeEncodeError:
        return text
    try:
        return _prefer_repair(text, raw.decode("utf-8"))
    except UnicodeDecodeError:
        salvage = raw.decode("utf-8", errors="replace")
        rep = salvage.count("\ufffd")
        cand_cjk = _cjk_count(salvage)
        orig_cjk = _cjk_count(text)
        if cand_cjk > orig_cjk and rep <= max(12, len(salvage) // 12):
            return salvage
        return text


def repair_plan_text(value):
    if isinstance(value, str):
        return repair_utf8_mojibake(value)
    if isinstance(value, dict):
        return {key: repair_plan_text(item) for key, item in value.items()}
    if isinstance(value, list):
        return [repair_plan_text(item) for item in value]
    return value