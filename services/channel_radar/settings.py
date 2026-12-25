"""Safe local settings for the Channel Radar pilot."""
from __future__ import annotations

import copy
import math
from pathlib import Path
import sys
from typing import Any

import yaml
from apscheduler.triggers.cron import CronTrigger

from services.channel_radar.secret_store import (
    SecretStoreError,
    clear_provider_api_key,
    credential_source,
    has_provider_api_key,
    has_local_provider_api_key,
    set_provider_api_key,
)
from src.utils.config import Config

BASE_PATH = Config.ROOT_DIR / "config" / "channel_radar.yaml"
LOCAL_PATH = Config.CONFIG_DIR / "channel_radar.local.yaml"
PROVIDER_ENV_KEYS = {
    "tikhub": "TIKHUB_API_KEY",
    "anydata": "ANYDATA_API_KEY",
}
DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "schedule_cron": "0 8,14,20 * * *",
    "request_timeout_sec": 30,
    "max_targets": 15,
    "retention_days": 30,
    "providers": {
        "tikhub": {
            "enabled": False,
            "max_daily_calls": 60,
            "max_daily_spend_usd": 1.0,
            "estimated_unit_cost_usd": 0.01,
        },
        "anydata": {
            "enabled": False,
            "max_daily_calls": 60,
            "max_daily_spend_usd": 1.0,
            "estimated_unit_cost_usd": 0.02,
        },
    },
}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config() -> dict[str, Any]:
    cfg = _merge(DEFAULT_CONFIG, _read_yaml(BASE_PATH))
    return _merge(cfg, _read_yaml(LOCAL_PATH))


def public_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load_config()
    providers: dict[str, dict[str, Any]] = {}
    for provider_id, provider_cfg in (cfg.get("providers") or {}).items():
        env_name = PROVIDER_ENV_KEYS.get(provider_id, "")
        raw_estimate = provider_cfg.get("estimated_unit_cost_usd")
        try:
            estimate = None if raw_estimate in (None, "") else float(raw_estimate)
        except (TypeError, ValueError, OverflowError):
            estimate = None
        if estimate is not None and not math.isfinite(estimate):
            estimate = None
        try:
            max_spend = float(provider_cfg.get("max_daily_spend_usd") or 0)
        except (TypeError, ValueError, OverflowError):
            max_spend = 0.0
        if not math.isfinite(max_spend):
            max_spend = 0.0
        providers[provider_id] = {
            "enabled": bool(provider_cfg.get("enabled")),
            "credential_configured": has_provider_api_key(provider_id),
            "credential_source": credential_source(provider_id),
            "local_credential_configured": has_local_provider_api_key(provider_id),
            "credential_storage": "Windows 当前用户 DPAPI" if sys.platform == "win32" else "Fernet（需配置 CHANNEL_RADAR_SECRET_KEY）",
            "credential_env": env_name,
            "max_daily_calls": int(provider_cfg.get("max_daily_calls") or 0),
            "max_daily_spend_usd": max_spend,
            "estimated_unit_cost_usd": estimate,
        }
    return {
        "enabled": bool(cfg.get("enabled")),
        "schedule_cron": str(cfg.get("schedule_cron") or ""),
        "request_timeout_sec": int(cfg.get("request_timeout_sec") or 30),
        "max_targets": int(cfg.get("max_targets") or 15),
        "retention_days": int(cfg.get("retention_days") or 30),
        "providers": providers,
    }


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    current = load_config()
    enabled = payload.get("enabled", current["enabled"])
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必须是布尔值")
    schedule = str(payload.get("schedule_cron", current["schedule_cron"])).strip()
    try:
        CronTrigger.from_crontab(schedule, timezone="Asia/Shanghai")
    except (ValueError, TypeError) as exc:
        raise ValueError("采样计划必须使用有效的 5 段 Cron 表达式") from exc

    providers = copy.deepcopy(current["providers"])
    updates = payload.get("providers", {})
    if not isinstance(updates, dict):
        raise ValueError("providers 必须是对象")
    credential_updates: dict[str, tuple[str, str | None]] = {}
    for provider_id, values in updates.items():
        if provider_id not in providers or not isinstance(values, dict):
            raise ValueError(f"未知来源配置: {provider_id}")
        provider = providers[provider_id]
        provider_enabled = values.get("enabled", provider["enabled"])
        if not isinstance(provider_enabled, bool):
            raise ValueError(f"{provider_id} enabled 必须是布尔值")
        try:
            calls = int(values.get("max_daily_calls", provider["max_daily_calls"]))
            spend = float(values.get("max_daily_spend_usd", provider["max_daily_spend_usd"]))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("每日调用上限和每日费用上限必须是有效数字") from exc
        estimate_raw = values.get("estimated_unit_cost_usd", provider.get("estimated_unit_cost_usd"))
        try:
            estimate = None if estimate_raw in (None, "") else float(estimate_raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("单次调用费用估算必须是有效数字") from exc
        if not math.isfinite(spend) or (estimate is not None and not math.isfinite(estimate)):
            raise ValueError("费用上限和单次调用费用估算必须是有限数字")
        if not 1 <= calls <= 500:
            raise ValueError("每日调用上限必须在 1 到 500 之间")
        if not 0.01 <= spend <= 100:
            raise ValueError("每日费用上限必须在 0.01 到 100 美元之间")
        if estimate is not None and not 0.001 <= estimate <= 10:
            raise ValueError("单次费用估算必须在 0.001 到 10 美元之间")
        api_key = values.get("api_key", "")
        clear_key = values.get("clear_api_key", False)
        if not isinstance(api_key, str):
            raise ValueError(f"{provider_id} API 密钥必须是文本")
        if not isinstance(clear_key, bool):
            raise ValueError(f"{provider_id} clear_api_key 必须是布尔值")
        api_key = api_key.strip()
        if len(api_key) > 8192:
            raise ValueError(f"{provider_id} API 密钥长度超出限制")
        if api_key and clear_key:
            raise ValueError(f"{provider_id} 不能同时设置和清除 API 密钥")
        if api_key:
            credential_updates[provider_id] = ("set", api_key)
        elif clear_key:
            credential_updates[provider_id] = ("clear", None)
        has_credential = bool(api_key) or (has_provider_api_key(provider_id) and not clear_key)
        if provider_enabled and not has_credential:
            raise ValueError(f"启用 {provider_id} 前请先填写 API 密钥")
        if provider_enabled and estimate is None:
            raise ValueError(f"启用 {provider_id} 前请先填写单次调用费用估算")
        provider.update(
            enabled=provider_enabled,
            max_daily_calls=calls,
            max_daily_spend_usd=round(spend, 4),
            estimated_unit_cost_usd=estimate,
        )

    timeout = int(payload.get("request_timeout_sec", current.get("request_timeout_sec", 30)))
    if not 5 <= timeout <= 60:
        raise ValueError("请求超时必须在 5 到 60 秒之间")
    max_targets = int(payload.get("max_targets", current.get("max_targets", 15)))
    if not 1 <= max_targets <= 100:
        raise ValueError("目标数量上限必须在 1 到 100 之间")

    saved = {
        "enabled": enabled,
        "schedule_cron": schedule,
        "request_timeout_sec": timeout,
        "max_targets": max_targets,
        "retention_days": int(current.get("retention_days", 30)),
        "providers": providers,
    }
    try:
        for provider_id, (operation, value) in credential_updates.items():
            if operation == "set" and value is not None:
                set_provider_api_key(provider_id, value)
            else:
                clear_provider_api_key(provider_id)
    except SecretStoreError as exc:
        raise ValueError(str(exc)) from exc
    LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCAL_PATH.write_text(yaml.safe_dump(saved, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return public_config(saved)
