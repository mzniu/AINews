"""Exceptions shared by WeChat Channels keystream and decrypt helpers."""
from __future__ import annotations


class WechatChannelsDecryptError(RuntimeError):
    """Decode key / file mismatch or incompatible keystream layout."""

    code = "decrypt_failed"


class KeystreamUnavailableError(WechatChannelsDecryptError):
    """No usable keystream could be produced; never silently swallowed."""

    code = "keystream_unavailable"
