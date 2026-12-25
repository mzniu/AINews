"""Signed download tokens and on-disk cache for resolved videos."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from services.wechat_channels_download.settings import get_download_link_ttl_seconds, get_signing_secret

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class DownloadToken:
    file_id: str
    expires_at: int
    signature: str

    def encode(self) -> str:
        payload = f"{self.file_id}.{self.expires_at}"
        return f"{payload}.{self.signature}"

    @staticmethod
    def decode(token: str) -> "DownloadToken":
        text = (token or "").strip()
        parts = text.split(".")
        if len(parts) != 3:
            raise ValueError("invalid token")
        file_id, expires_raw, signature = parts
        if not _TOKEN_RE.match(file_id) or not _TOKEN_RE.match(signature):
            raise ValueError("invalid token")
        expires_at = int(expires_raw)
        expected = _sign(f"{file_id}.{expires_at}")
        if not hmac.compare_digest(expected, signature):
            raise ValueError("invalid signature")
        if expires_at < int(time.time()):
            raise ValueError("expired")
        return DownloadToken(file_id=file_id, expires_at=expires_at, signature=signature)


def _sign(payload: str) -> str:
    digest = hmac.new(
        get_signing_secret().encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:32]


def issue_download_token(file_id: str) -> DownloadToken:
    expires_at = int(time.time()) + get_download_link_ttl_seconds()
    payload = f"{file_id}.{expires_at}"
    return DownloadToken(file_id=file_id, expires_at=expires_at, signature=_sign(payload))


def cache_key_for_share_url(share_url: str) -> str:
    return hashlib.sha256(share_url.encode("utf-8")).hexdigest()[:24]


def write_cache_meta(path: Path, meta: dict) -> None:
    """Write metadata atomically so a failed write never leaves a truncated .json."""
    payload = json.dumps(meta, ensure_ascii=False, indent=2)
    tmp_path = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def read_cache_meta(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
