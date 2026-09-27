"""Video decrypt helpers for WeChat Channels encrypted MP4."""
from __future__ import annotations

import re

import requests
from loguru import logger

from services.wechat_channels_download.isaac64 import Isaac64
from services.wechat_channels_download.settings import KEYSTREAM_SIZE, get_keystream_api_base


class WechatChannelsDecryptError(RuntimeError):
    pass


def is_likely_mp4(data: bytes) -> bool:
    return len(data) >= 8 and data[4:8] == b"ftyp"


def xor_decrypt_prefix(encrypted: bytes, keystream: bytes) -> bytes:
    decrypt_len = min(KEYSTREAM_SIZE, len(encrypted), len(keystream))
    if decrypt_len <= 0:
        return encrypted
    head = bytes(a ^ b for a, b in zip(encrypted[:decrypt_len], keystream[:decrypt_len]))
    return head + encrypted[decrypt_len:]


def _parse_keystream_payload(payload: object) -> bytes | None:
    if payload is None:
        return None
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    if isinstance(payload, str):
        text = payload.strip()
        if not text:
            return None
        if re.fullmatch(r"[0-9a-fA-F]+", text.replace(" ", "")):
            cleaned = text.replace(" ", "").replace("\n", "").replace("\r", "").replace("\t", "")
            try:
                return bytes.fromhex(cleaned)
            except ValueError:
                return None
    if isinstance(payload, dict):
        for key in ("keystream", "keystream_hex", "data", "hex"):
            if key in payload:
                parsed = _parse_keystream_payload(payload[key])
                if parsed:
                    return parsed
    if isinstance(payload, list):
        try:
            return bytes(int(x) & 0xFF for x in payload)
        except (TypeError, ValueError):
            return None
    return None


def fetch_keystream_from_sidecar(decode_key: str, *, timeout: float = 30.0) -> bytes:
    base = get_keystream_api_base()
    if not base:
        raise WechatChannelsDecryptError(
            "未配置 WECHAT_CHANNELS_KEYSTREAM_API_URL，无法生成解密密钥流。"
            "请部署 evil0ctal/wechat-decrypt-api 并设置该环境变量。"
        )

    url = f"{base}/api/keystream"
    session = requests.Session()
    last_error = ""
    for body in (
        {"decode_key": decode_key},
        {"decodeKey": decode_key},
    ):
        try:
            resp = session.post(url, json=body, timeout=timeout)
        except requests.RequestException as exc:
            last_error = str(exc)
            continue
        if resp.status_code >= 400:
            last_error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            continue
        try:
            data = resp.json()
        except ValueError:
            data = resp.text
        parsed = _parse_keystream_payload(data)
        if parsed and len(parsed) >= 1024:
            if len(parsed) > KEYSTREAM_SIZE:
                parsed = parsed[:KEYSTREAM_SIZE]
            return parsed
        parsed = _parse_keystream_payload(resp.content)
        if parsed and len(parsed) >= 1024:
            if len(parsed) > KEYSTREAM_SIZE:
                parsed = parsed[:KEYSTREAM_SIZE]
            return parsed

    raise WechatChannelsDecryptError(f"密钥流服务调用失败: {last_error or url}")


def generate_keystream_local(decode_key: str) -> bytes:
    """Best-effort keystream; production should prefer WASM sidecar."""
    candidates: list[bytes] = []
    for word_format in ("be_swap32", "le_swap32", "raw_le", "raw_be"):
        stream = Isaac64(decode_key).generate_keystream(KEYSTREAM_SIZE, word_format=word_format)
        candidates.append(stream)
        candidates.append(stream[::-1])
    # Prefer reversed be_swap32 first (common WxIsaac64 layout).
    return candidates[1] if len(candidates) > 1 else candidates[0]


def build_keystream(decode_key: str) -> bytes:
    sidecar_base = get_keystream_api_base()
    if sidecar_base:
        try:
            stream = fetch_keystream_from_sidecar(decode_key)
            if len(stream) == KEYSTREAM_SIZE:
                return stream
            if len(stream) > KEYSTREAM_SIZE:
                return stream[:KEYSTREAM_SIZE]
            return stream + b"\x00" * (KEYSTREAM_SIZE - len(stream))
        except WechatChannelsDecryptError:
            logger.warning("Sidecar keystream failed, falling back to pure Python ISAAC64")
    stream = generate_keystream_local(decode_key)
    return stream[::-1]


def decrypt_wechat_channels_video(encrypted: bytes, decode_key: str) -> bytes:
    if is_likely_mp4(encrypted):
        return encrypted

    keystream = build_keystream(decode_key)
    decrypted = xor_decrypt_prefix(encrypted, keystream)
    if is_likely_mp4(decrypted):
        return decrypted

    # Sidecar may already return reversed stream; retry without reverse.
    alt = xor_decrypt_prefix(encrypted, keystream[::-1])
    if is_likely_mp4(alt):
        return alt

    raise WechatChannelsDecryptError(
        "视频解密失败：decode_key 与下载文件不匹配，或密钥流算法不兼容。"
        "建议配置 WECHAT_CHANNELS_KEYSTREAM_API_URL 指向 wechat-decrypt-api。"
    )
