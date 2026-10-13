"""Standalone Fun-ASR inference (run with the isolated venv Python)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def _ms(value) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return 0.0
    if n >= 20:
        return n / 1000.0
    return n


def parse_result(result) -> list[dict]:
    if not result:
        return []
    item = result[0] if isinstance(result, list) else result
    if not isinstance(item, dict):
        text = str(item or "").strip()
        return [{"start": 0.0, "end": 1e9, "text": text}] if text else []
    sentences = item.get("sentence_info") or []
    chunks = []
    for row in sentences:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        start = _ms(row.get("start") if row.get("start") is not None else row.get("begin_time"))
        end = _ms(row.get("end") if row.get("end") is not None else row.get("end_time") or start)
        chunks.append({"start": start, "end": end, "text": text})
    if chunks:
        return chunks
    text = str(item.get("text") or "").strip()
    if not text:
        return []
    return [{"start": 0.0, "end": 1e9, "text": text}]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--wav", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--language", default="中文")
    args = parser.parse_args()

    os.environ.setdefault("MODELSCOPE_CACHE", str(Path(args.model_dir).parent.parent / "ms_cache"))
    from funasr import AutoModel

    device = args.device
    if device == "auto":
        try:
            import torch

            device = "cuda:0" if torch.cuda.is_available() else "cpu"
        except Exception:
            device = "cpu"

    model = AutoModel(
        model=str(args.model_dir),
        device=device,
        disable_update=True,
        trust_remote_code=True,
    )
    raw = model.generate(
        input=str(args.wav),
        cache={},
        batch_size=1,
        language=args.language,
        itn=True,
    )
    chunks = parse_result(raw)
    Path(args.out).write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
