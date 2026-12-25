"""Rule-based de-AI-trace pass for social copy blocks."""
from __future__ import annotations

import re

_WRITTEN = ("此外", "因此", "综上", "综上所述", "由此可见", "换言之", "不难发现")
_FILLER = (
    "值得注意的是",
    "毋庸置疑",
    "在当今社会",
    "在当今",
    "随着人工智能的发展",
    "随着科技的发展",
    "从某种意义上说",
    "可以说",
    "众所周知",
    "毫无疑问",
    "不难发现",
    "深入探讨",
    "全方位",
    "值得一提的是",
)
_OPENERS = re.compile(
    r"^(近年来|随着[^，。]{2,20}的发展|在[^，。]{2,12}背景下|众所周知)[，,]"
)


def _text(value) -> str:
    return str(value or "").strip()


def _split_sentences(block: str) -> list[str]:
    parts = re.split(r"([。！？\n])", block)
    if not parts:
        return []
    sentences: list[str] = []
    buf = ""
    for part in parts:
        buf += part
        if part in "。！？\n" or (part.endswith("\n") and buf.strip()):
            if buf.strip():
                sentences.append(buf.strip())
            buf = ""
    if buf.strip():
        sentences.append(buf.strip())
    return sentences


def humanize_sentence(sentence: str) -> str:
    line = _text(sentence)
    if not line:
        return ""
    for word in _FILLER:
        line = line.replace(word, "")
    for word in _WRITTEN:
        if line.startswith(word):
            line = line[len(word) :].lstrip("，,、 ")
    line = _OPENERS.sub("", line)
    line = re.sub(r"[ \t]{2,}", " ", line)
    line = re.sub(r"^[,，、]+", "", line)
    return line.strip()


def humanize_paragraph(text: str) -> str:
    if not _text(text):
        return ""
    paragraphs = re.split(r"\n{2,}", text)
    cleaned: list[str] = []
    for para in paragraphs:
        sentences = _split_sentences(para.replace("\n", ""))
        if not sentences:
            continue
        rows = [humanize_sentence(s) for s in sentences]
        rows = [row for row in rows if row]
        if rows:
            cleaned.append("".join(f"{row}。" if row[-1] not in "。！？" else row for row in rows))
    return "\n\n".join(cleaned).strip()


def humanize_wechat(block: dict) -> dict:
    if not isinstance(block, dict):
        return {}
    out = dict(block)
    body = humanize_paragraph(_text(block.get("body")))
    if body:
        out["body"] = body
    title = humanize_sentence(_text(block.get("title")))
    if title:
        out["title"] = title
    titles = []
    for item in block.get("titles") or []:
        if isinstance(item, str):
            row = humanize_sentence(item)
            if row:
                titles.append({"text": row, "strategy": ""})
        elif isinstance(item, dict):
            row = humanize_sentence(_text(item.get("text") or item.get("title")))
            if row:
                titles.append({
                    "text": row,
                    "strategy": _text(item.get("strategy")),
                })
    if titles:
        out["titles"] = titles
    return out


def humanize_xiaohongshu(block: dict) -> dict:
    if not isinstance(block, dict):
        return {}
    out = dict(block)
    body = humanize_paragraph(_text(block.get("body")))
    if body:
        out["body"] = body
    title = humanize_sentence(_text(block.get("title")))
    if title:
        out["title"] = title
    return out


def humanize_draft(draft: dict, *, style: str = "") -> dict:
    """Return a new draft with softened wechat/xiaohongshu prose."""
    if not isinstance(draft, dict):
        return {}
    merged = dict(draft)
    wechat = draft.get("wechat")
    if isinstance(wechat, dict):
        block = humanize_wechat(wechat)
        if style == "khazix":
            block = dict(block)
            block["style"] = "khazix"
        merged["wechat"] = block
    xhs = draft.get("xiaohongshu")
    if isinstance(xhs, dict):
        merged["xiaohongshu"] = humanize_xiaohongshu(xhs)
    return merged