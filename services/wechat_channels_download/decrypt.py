"""Video decrypt helpers for WeChat Channels encrypted MP4."""
from __future__ import annotations

from services.wechat_channels_download.errors import (
    KeystreamUnavailableError,
    WechatChannelsDecryptError,
)
from services.wechat_channels_download.keystream import (
    get_effective_keystream_mode,
    get_keystream,
)
from services.wechat_channels_download.settings import KEYSTREAM_SIZE


def is_likely_mp4(data: bytes) -> bool:
    return len(data) >= 8 and data[4:8] == b"ftyp"


def xor_decrypt_prefix(encrypted: bytes, keystream: bytes) -> bytes:
    decrypt_len = min(KEYSTREAM_SIZE, len(encrypted), len(keystream))
    if decrypt_len <= 0:
        return encrypted
    head = bytes(a ^ b for a, b in zip(encrypted[:decrypt_len], keystream[:decrypt_len]))
    return head + encrypted[decrypt_len:]


def build_keystream(decode_key: str) -> bytes:
    return get_keystream(decode_key)


def decrypt_wechat_channels_video(encrypted: bytes, decode_key: str) -> bytes:
    if is_likely_mp4(encrypted):
        return encrypted

    keystream = build_keystream(decode_key)
    decrypted = xor_decrypt_prefix(encrypted, keystream)
    if is_likely_mp4(decrypted):
        return decrypted

    try:
        effective_mode = get_effective_keystream_mode()
    except KeystreamUnavailableError:
        effective_mode = "unknown"

    # Only legacy providers (sidecar/python) may return an unreversed stream;
    # local_wasm already reverses inside wasm_isaac_generate and has no retry.
    if effective_mode != "local_wasm":
        alt = xor_decrypt_prefix(encrypted, keystream[::-1])
        if is_likely_mp4(alt):
            return alt

    raise WechatChannelsDecryptError(
        f"视频解密失败：decode_key 与下载文件不匹配，或密钥流算法不兼容（模式={effective_mode}）。"
    )
