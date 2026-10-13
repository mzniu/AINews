"""Local Fun-ASR transcription. Cloud API is not used."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from loguru import logger

from services.funasr_local.infer import run_local_transcribe
from services.funasr_local.runtime import is_usable


def transcribe_wav(wav_path: Path, profile: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    del profile  # kept for call-site compatibility
    if not is_usable():
        return []
    path = Path(wav_path)
    if not path.is_file() or path.stat().st_size < 8:
        return []
    try:
        return run_local_transcribe(path)
    except Exception as exc:
        logger.warning(f"viral_ref local Fun-ASR failed: {exc}")
        return []
