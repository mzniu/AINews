"""Split pasted copy into a viral-ref blueprint (no ffmpeg / ASR / VL)."""
from __future__ import annotations

import json
import re
from typing import Any

from loguru import logger

from services.viral_ref.settings import load_viral_ref_settings

SCRIPT_ANALYZER = "script_structure_v1"
_ROLES = ("hook", "body", "cta")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;])\s*")


def _script_cfg() -> dict[str, Any]:
    return load_viral_ref_settings().get("script") or {}


def _remix_cfg() -> dict[str, Any]:
    return load_viral_ref_settings().get("remix") or {}


def _analyze_cfg() -> dict[str, Any]:
    return load_viral_ref_settings().get("analyze") or {}


def normalize_script_text(text: str) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def validate_script_text(text: str) -> str:
    cleaned = normalize_script_text(text)
    n = len(cleaned)
    min_chars = int(_script_cfg().get("min_chars") or 40)
    max_chars = int(_script_cfg().get("max_chars") or 4000)
    if n < min_chars:
        raise ValueError(f"文案太短，至少 {min_chars} 字")
    if n > max_chars:
        raise ValueError(f"文案太长，最多 {max_chars} 字")
    return cleaned


def estimate_duration_sec(text: str) -> float:
    chars_per_sec = float(_script_cfg().get("chars_per_sec") or 4.5) or 4.5
    min_s = float(_analyze_cfg().get("min_segment_sec") or 0.2)
    max_s = float(_analyze_cfg().get("max_segment_sec") or 12.0)
    raw = len((text or "").strip()) / chars_per_sec
    return round(min(max_s, max(min_s, raw)), 3)


def _visual_query_from_text(text: str) -> str:
    compact = re.sub(r"\s+", "", (text or "").strip())
    return compact[:16] or "画面"


def rule_split_script(text: str, *, max_slots: int) -> list[dict[str, str]]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if len(blocks) < 2:
        blocks = [p.strip() for p in _SENTENCE_SPLIT.split(text) if p.strip()]
    if not blocks:
        blocks = [text.strip()]
    max_slots = max(1, int(max_slots))
    while len(blocks) > max_slots:
        mid = len(blocks) // 2
        blocks = blocks[:mid] + [blocks[mid] + blocks[mid + 1]] + blocks[mid + 2 :]
    parts: list[dict[str, str]] = []
    last = len(blocks) - 1
    for i, block in enumerate(blocks):
        if i == 0:
            role = "hook"
        elif i == last and last > 0:
            role = "cta"
        else:
            role = "body"
        parts.append(
            {
                "role": role,
                "speech_text": block,
                "visual_query": _visual_query_from_text(block),
                "visual_intent": "按口播内容配图",
            }
        )
    return parts


def _normalize_llm_parts(payload: Any, *, max_slots: int) -> list[dict[str, str]] | None:
    if isinstance(payload, dict):
        rows = payload.get("segments")
    elif isinstance(payload, list):
        rows = payload
    else:
        return None
    if not isinstance(rows, list) or not rows:
        return None
    parts: list[dict[str, str]] = []
    for row in rows[: max(1, int(max_slots))]:
        if not isinstance(row, dict):
            continue
        speech = str(row.get("speech_text") or row.get("text") or "").strip()
        if not speech:
            continue
        role = str(row.get("role") or "body").strip().lower()
        if role not in _ROLES:
            role = "body"
        query = str(row.get("visual_query") or "").strip() or _visual_query_from_text(speech)
        intent = str(row.get("visual_intent") or "").strip() or "按口播内容配图"
        parts.append(
            {
                "role": role,
                "speech_text": speech,
                "visual_query": query[:48],
                "visual_intent": intent[:80],
            }
        )
    if not parts:
        return None
    if parts[0]["role"] != "hook":
        parts[0]["role"] = "hook"
    if len(parts) > 1:
        parts[-1]["role"] = "cta"
    return parts


def llm_split_script(text: str, *, max_slots: int) -> list[dict[str, str]] | None:
    from services.ingestion.article_score_llm import _build_client, _resolve_language_model
    from services.model_config.token_usage import complete_chat

    client, profile = _build_client()
    if client is None:
        return None
    model = _resolve_language_model()
    prompt = (
        "把下面口播文案拆成短视频分镜 JSON。只输出 JSON。\n"
        f"最多 {max_slots} 段。role 只能是 hook / body / cta。\n"
        "每段需要：speech_text（该镜口播原文切片）、visual_query（给素材库的短检索词，≤16字）、"
        "visual_intent（配图意图，≤40字）。\n"
        "首段 hook，末段 cta，中间 body。不要发明文案里没有的事实。\n"
        '格式：{"segments":[{"role":"hook","speech_text":"","visual_query":"","visual_intent":""}]}\n\n'
        f"文案：\n{text}"
    )
    try:
        response = complete_chat(
            client,
            kind="language",
            profile=profile,
            task="viral_ref_script",
            model=model,
            messages=[
                {"role": "system", "content": "你是短视频分镜编剧，只输出 JSON。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=1200,
            response_format={"type": "json_object"},
        )
        raw = (response.choices[0].message.content or "").strip()
        if not raw:
            return None
        return _normalize_llm_parts(json.loads(raw), max_slots=max_slots)
    except Exception as exc:
        logger.warning("viral_ref script LLM split failed: {}", exc)
        return None


def _assemble_blueprint(parts: list[dict[str, str]]) -> dict[str, Any]:
    cursor = 0.0
    segments: list[dict[str, Any]] = []
    for i, part in enumerate(parts):
        speech = part["speech_text"]
        dur = estimate_duration_sec(speech)
        start = cursor
        end = round(start + dur, 3)
        segments.append(
            {
                "index": i,
                "start_sec": round(start, 3),
                "end_sec": end,
                "duration_sec": dur,
                "role": part["role"],
                "speech_text": speech,
                "transcript": speech,
                "visual_query": part.get("visual_query") or _visual_query_from_text(speech),
                "visual_intent": part.get("visual_intent") or "",
            }
        )
        cursor = end
    return {
        "version": 2,
        "analyzer": SCRIPT_ANALYZER,
        "duration_sec": round(cursor, 3),
        "segment_count": len(segments),
        "segments": segments,
        "notes": ["来源为粘贴文案；按时长估算分镜，未使用原片画面或原声。"],
    }


def build_script_blueprint(text: str) -> dict[str, Any]:
    cleaned = validate_script_text(text)
    max_slots = int(_remix_cfg().get("max_flash_slots") or 5)
    parts = llm_split_script(cleaned, max_slots=max_slots)
    if not parts:
        parts = rule_split_script(cleaned, max_slots=max_slots)
    return _assemble_blueprint(parts)
