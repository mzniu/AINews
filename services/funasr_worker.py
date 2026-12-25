"""Standalone Fun-ASR inference (run with the isolated venv Python)."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

_NEG = float("-inf")
_SENTENCE_BREAKS = "。！？!?；;\n"


def align_log_probs(log_probs: list[list[float]], targets: list[int], blank: int = 0) -> list[dict]:
    """CTC forced alignment matching torchaudio.functional.forced_align's item shape.

    PyTorch 2.12 and later ship no torchaudio build. Fun-ASR-Nano still calls
    forced_align for character timestamps, so this is the in-process replacement.
    ``log_probs`` is (T, C) log-softmax output. Times are frame indexes.
    """
    if not log_probs:
        return []
    frames = log_probs
    t_len = len(frames)
    labels = [int(blank)]
    for tok in targets:
        labels.append(int(tok))
        labels.append(int(blank))
    u_len = len(labels)

    def at(frame: list[float], index: int) -> float:
        if index < 0 or index >= len(frame):
            return _NEG
        try:
            return float(frame[index])
        except (TypeError, ValueError):
            return _NEG

    dp = [[_NEG] * u_len for _ in range(t_len)]
    back = [[0] * u_len for _ in range(t_len)]
    dp[0][0] = at(frames[0], labels[0])
    if u_len > 1:
        dp[0][1] = at(frames[0], labels[1])
        back[0][1] = 1
    for t in range(1, t_len):
        prev = dp[t - 1]
        frame = frames[t]
        for u in range(u_len):
            emit = at(frame, labels[u])
            best = prev[u] + emit
            choice = 0
            if u >= 1:
                advance = prev[u - 1] + emit
                if advance > best:
                    best = advance
                    choice = 1
            if u >= 2 and labels[u] != blank and labels[u] != labels[u - 2]:
                skip = prev[u - 2] + emit
                if skip > best:
                    best = skip
                    choice = 2
            dp[t][u] = best
            back[t][u] = choice
    end_u = u_len - 1
    if u_len >= 2 and dp[t_len - 1][u_len - 2] > dp[t_len - 1][end_u]:
        end_u = u_len - 2
    if math.isinf(dp[t_len - 1][end_u]):
        return []
    path = [0] * t_len
    u = end_u
    path[t_len - 1] = u
    for t in range(t_len - 1, 0, -1):
        choice = back[t][u]
        if choice == 1:
            u -= 1
        elif choice == 2:
            u -= 2
        if u < 0:
            return []
        path[t - 1] = u
    aligned = [labels[index] for index in path]
    scores: list[float] = []
    for t, tok in enumerate(aligned):
        try:
            scores.append(math.exp(at(frames[t], tok)))
        except OverflowError:
            scores.append(1.0)
    items: list[dict] = []
    t = 0
    while t < t_len:
        tok = aligned[t]
        if tok == blank:
            t += 1
            continue
        end = t + 1
        while end < t_len and aligned[end] == tok:
            end += 1
        items.append(
            {
                "token": int(tok),
                "start_time": t,
                "end_time": end,
                "score": round(max(scores[t:end]), 3),
            }
        )
        t = end
    return items


def _forced_align(log_probs, targets, blank: int = 0):
    try:
        rows = log_probs
        toks = targets
        if hasattr(rows, "detach"):
            import torch

            rows = rows.detach().to(dtype=torch.float32, device="cpu")
            if getattr(rows, "ndim", 1) == 3:
                rows = rows[0]
            rows = rows.tolist()
        if hasattr(toks, "detach"):
            import torch

            toks = toks.detach().to(dtype=torch.long, device="cpu")
            if getattr(toks, "ndim", 1) == 2:
                toks = toks[0]
            toks = toks.tolist()
        return align_log_probs(rows, [int(v) for v in toks], blank=int(blank))
    except Exception:
        return []


def install_forced_align_fallback() -> None:
    """Bind the torch-only aligner when torchaudio cannot be imported."""
    try:
        import torchaudio  # noqa: F401
    except Exception:
        pass
    else:
        return
    import importlib
    import sys

    utils = importlib.import_module("funasr.models.fun_asr_nano.tools.utils")
    utils.forced_align = _forced_align
    model_mod = sys.modules.get("funasr.models.fun_asr_nano.model")
    if model_mod is not None:
        model_mod.forced_align = _forced_align


def chunks_from_token_timestamps(timestamps, *, pause_sec: float = 0.45) -> list[dict]:
    """Group character timestamps into phrase chunks with real start/end seconds."""
    if not isinstance(timestamps, list):
        return []
    chunks: list[dict] = []
    buf: list[dict] = []

    def flush() -> None:
        nonlocal buf
        if not buf:
            return
        parts: list[str] = []
        for row in buf:
            token = str(row.get("token") or "")
            if not token:
                continue
            if (
                parts
                and token[0].isascii()
                and token[0].isalnum()
                and parts[-1]
                and parts[-1][-1].isascii()
                and parts[-1][-1].isalnum()
            ):
                parts.append(" ")
            parts.append(token)
        text = "".join(parts).strip()
        if text:
            try:
                start = float(buf[0].get("start_time") or 0)
            except (TypeError, ValueError):
                start = 0.0
            try:
                end = float(buf[-1].get("end_time") or start)
            except (TypeError, ValueError):
                end = start
            chunks.append({"start": start, "end": max(end, start), "text": text})
        buf = []

    prev_end = None
    for row in timestamps:
        if not isinstance(row, dict):
            continue
        token = str(row.get("token") or "")
        if not token:
            continue
        try:
            start = float(row.get("start_time") or 0)
        except (TypeError, ValueError):
            start = 0.0
        if buf and prev_end is not None and start - prev_end >= pause_sec:
            flush()
        buf.append(row)
        try:
            prev_end = float(row.get("end_time") or start)
        except (TypeError, ValueError):
            prev_end = start
        if any(ch in _SENTENCE_BREAKS for ch in token):
            flush()
            prev_end = None
    flush()
    return chunks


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
    timed = chunks_from_token_timestamps(item.get("timestamps") or item.get("ctc_timestamps") or [])
    if timed:
        return timed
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
    install_forced_align_fallback()
    from funasr import AutoModel

    install_forced_align_fallback()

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
