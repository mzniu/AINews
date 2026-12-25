"""Encrypted local storage for Channel Radar provider credentials.

Windows uses user-scoped DPAPI. Other platforms require a Fernet key in
CHANNEL_RADAR_SECRET_KEY so provider credentials are never written in plaintext.
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
import threading
from ctypes import wintypes
from typing import Any

from src.utils.config import Config

SECRET_PATH = Config.CONFIG_DIR / "channel_radar.secrets.bin"
_LOCK = threading.RLock()
_ENV_KEYS = {"tikhub": "TIKHUB_API_KEY", "anydata": "ANYDATA_API_KEY"}


class SecretStoreError(ValueError):
    """Credential could not be safely read or written."""


def _windows_crypt(data: bytes, *, protect: bool) -> bytes:
    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(wintypes.BYTE))]

    buffer = ctypes.create_string_buffer(data, len(data))
    source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(wintypes.BYTE)))
    destination = DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(DataBlob), wintypes.LPCWSTR, ctypes.POINTER(DataBlob), ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if protect:
        ok = crypt32.CryptProtectData(
            ctypes.byref(source), "AINews Channel Radar", None, None, None, 1, ctypes.byref(destination)
        )
    else:
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(source), None, None, None, None, 1, ctypes.byref(destination)
        )
    if not ok:
        raise SecretStoreError("Windows 用户凭据加密服务调用失败")
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        kernel32.LocalFree(destination.pbData)


def _protect(data: bytes) -> bytes:
    if sys.platform == "win32":
        return b"DPAPI1\0" + _windows_crypt(data, protect=True)
    key = os.getenv("CHANNEL_RADAR_SECRET_KEY", "").strip()
    if not key:
        raise SecretStoreError("当前系统请配置 CHANNEL_RADAR_SECRET_KEY 后再从页面保存 API 密钥")
    try:
        from cryptography.fernet import Fernet

        return b"FERNET1\0" + Fernet(key.encode("ascii")).encrypt(data)
    except (ValueError, UnicodeEncodeError) as exc:
        raise SecretStoreError("CHANNEL_RADAR_SECRET_KEY 格式无效") from exc


def _unprotect(data: bytes) -> bytes:
    if data.startswith(b"DPAPI1\0"):
        if sys.platform != "win32":
            raise SecretStoreError("此凭据由 Windows 用户账户加密，当前系统无法解密")
        return _windows_crypt(data[7:], protect=False)
    if data.startswith(b"FERNET1\0"):
        key = os.getenv("CHANNEL_RADAR_SECRET_KEY", "").strip()
        if not key:
            raise SecretStoreError("读取 API 密钥需要配置 CHANNEL_RADAR_SECRET_KEY")
        try:
            from cryptography.fernet import Fernet, InvalidToken

            return Fernet(key.encode("ascii")).decrypt(data[8:])
        except (ValueError, UnicodeEncodeError, InvalidToken) as exc:
            raise SecretStoreError("API 密钥无法解密，请检查 CHANNEL_RADAR_SECRET_KEY") from exc
    raise SecretStoreError("本地凭据文件格式无效")


def _load() -> dict[str, str]:
    if not SECRET_PATH.is_file():
        return {}
    try:
        decoded = _unprotect(SECRET_PATH.read_bytes())
        raw: Any = json.loads(decoded.decode("utf-8"))
    except SecretStoreError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SecretStoreError("本地 API 密钥文件无法读取") from exc
    if not isinstance(raw, dict):
        raise SecretStoreError("本地 API 密钥文件格式无效")
    return {key: value for key, value in raw.items() if key in _ENV_KEYS and isinstance(value, str)}


def _save(values: dict[str, str]) -> None:
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    encrypted = _protect(json.dumps(values, ensure_ascii=False).encode("utf-8"))
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=SECRET_PATH.parent, prefix=".channel-radar-", delete=False) as handle:
            temp_name = handle.name
            handle.write(encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temp_name, 0o600)
        os.replace(temp_name, SECRET_PATH)
    except OSError as exc:
        raise SecretStoreError("无法保存加密后的 API 密钥") from exc
    finally:
        if temp_name and os.path.exists(temp_name):
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def get_provider_api_key(provider_id: str) -> str:
    env_name = _ENV_KEYS.get(provider_id)
    if not env_name:
        raise SecretStoreError("未知 API 来源")
    env_value = os.getenv(env_name, "").strip()
    if env_value:
        return env_value
    with _LOCK:
        return _load().get(provider_id, "")


def has_provider_api_key(provider_id: str) -> bool:
    try:
        return bool(get_provider_api_key(provider_id))
    except SecretStoreError:
        return False


def has_local_provider_api_key(provider_id: str) -> bool:
    try:
        with _LOCK:
            return bool(_load().get(provider_id))
    except SecretStoreError:
        return False


def set_provider_api_key(provider_id: str, value: str) -> None:
    if provider_id not in _ENV_KEYS:
        raise SecretStoreError("未知 API 来源")
    with _LOCK:
        values = _load()
        values[provider_id] = value
        _save(values)


def clear_provider_api_key(provider_id: str) -> None:
    if provider_id not in _ENV_KEYS:
        raise SecretStoreError("未知 API 来源")
    with _LOCK:
        values = _load()
        values.pop(provider_id, None)
        if values:
            _save(values)
        else:
            SECRET_PATH.unlink(missing_ok=True)


def credential_source(provider_id: str) -> str | None:
    env_name = _ENV_KEYS.get(provider_id)
    if env_name and os.getenv(env_name, "").strip():
        return "environment"
    return "secure_store" if has_provider_api_key(provider_id) else None
