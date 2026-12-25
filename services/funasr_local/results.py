from __future__ import annotations

from typing import Any

from services.funasr_worker import chunks_from_token_timestamps


def _ms_to_sec(value: Any) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0.0
    if n > 1000 or n >= 20:
        return n / 1000.0
    return n


def parse_funasr_generate(result: Any) -> list[dict[str, Any]]:
    if not result:
        return []
    item = result[0] if isinstance(result, list) else result
    if not isinstance(item, dict):
        text = str(item or "").strip()
        return [{"start": 0.0, "end": 1e9, "text": text}] if text else []

    sentences = item.get("sentence_info") or item.get("sentence") or []
    chunks: list[dict[str, Any]] = []
    if isinstance(sentences, list):
        for row in sentences:
            if not isinstance(row, dict):
                continue
            text = str(row.get("text") or "").strip()
            if not text:
                continue
            start = _ms_to_sec(row.get("start") if row.get("start") is not None else row.get("begin_time"))
            end = _ms_to_sec(row.get("end") if row.get("end") is not None else row.get("end_time") or start)
            chunks.append({"start": start, "end": end, "text": text})
    if chunks:
        return chunks

    timed = chunks_from_token_timestamps(item.get("timestamps") or item.get("ctc_timestamps") or [])
    if timed:
        return timed

    text = str(item.get("text") or "").strip()
    if not text:
        return []
    return [{"start": 0.0, "end": 1e9, "text": text}]
