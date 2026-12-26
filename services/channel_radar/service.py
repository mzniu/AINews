"""Persistence, provider execution and budget enforcement for Channel Radar."""
from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import BigInteger, case, cast, exists, func, or_, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from services.channel_radar.contracts import ProviderError
from services.channel_radar.normalize import _canonical_channel_url, normalize_account, normalize_video, video_topics
from services.channel_radar.providers.anydata import AnyDataProvider
from services.channel_radar.providers.tikhub import TikHubProvider
from services.channel_radar.secret_store import has_provider_api_key
from services.channel_radar.settings import load_config, public_config
from src.db.models.channel_radar import (
    ChannelRadarLabel,
    ChannelRadarBaseline,
    ChannelRadarObservation,
    ChannelRadarProbeRun,
    ChannelRadarTarget,
)

PROVIDER_CLASSES = {"anydata": AnyDataProvider, "tikhub": TikHubProvider}
PROVIDER_INFO = {
    "anydata": {
        "name": "AnyData",
        "capabilities": ["account_search", "account_videos", "keyword_search"],
        "account_ref_label": "视频号账号 ID",
    },
    "tikhub": {
        "name": "TikHub",
        "capabilities": ["account_videos", "keyword_search", "channel_id_resolution"],
        "account_ref_label": "Finder 用户名",
    },
}
BEIJING_TZ = ZoneInfo("Asia/Shanghai")
logger = logging.getLogger(__name__)


def _json_load(raw: str | None, fallback: Any) -> Any:
    try:
        value = json.loads(raw or "")
        return value
    except (TypeError, ValueError):
        return fallback


def _raw_like_count(item: dict[str, Any]) -> int:
    sources = [item]
    for key in ("metrics", "statistics", "interaction", "interactions"):
        nested = item.get(key)
        if isinstance(nested, dict):
            sources.insert(0, nested)
    for source in sources:
        for key in ("like_count", "likes", "likeCount", "liked_count", "digg_count"):
            value = source.get(key)
            try:
                return max(0, int(str(value).replace(",", "")))
            except (TypeError, ValueError, OverflowError):
                continue
    return 0


def _provider_config(cfg: dict[str, Any], provider_id: str) -> dict[str, Any]:
    return (cfg.get("providers") or {}).get(provider_id) or {}


def provider_catalog(*, cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    cfg = cfg or load_config()
    public = public_config(cfg)
    items = []
    for provider_id, info in PROVIDER_INFO.items():
        provider_cfg = public["providers"].get(provider_id) or {}
        items.append(
            {
                "id": provider_id,
                **info,
                **provider_cfg,
                "ready": bool(cfg.get("enabled"))
                and bool(provider_cfg.get("enabled"))
                and bool(provider_cfg.get("credential_configured"))
                and provider_cfg.get("estimated_unit_cost_usd") is not None,
            }
        )
    return items


def _provider(provider_id: str, *, cfg: dict[str, Any] | None = None):
    cfg = cfg or load_config()
    provider_cls = PROVIDER_CLASSES.get(provider_id)
    if provider_cls is None:
        raise ProviderError("unsupported", f"未知来源: {provider_id}")
    if not bool(cfg.get("enabled")):
        raise ProviderError("pilot_disabled", "视频号雷达试点尚未启用")
    provider_cfg = _provider_config(cfg, provider_id)
    if not bool(provider_cfg.get("enabled")):
        raise ProviderError("provider_disabled", "该来源尚未启用")
    if not has_provider_api_key(provider_id):
        raise ProviderError("credential_missing", "尚未配置该来源的 API 凭据")
    timeout = max(5, min(60, int(cfg.get("request_timeout_sec") or 30)))
    if provider_id == "tikhub":
        # TikHub documents that WeChat may respond slowly and recommends 30s.
        timeout = max(30, timeout)
    return provider_cls(timeout=timeout)


def serialize_target(row: ChannelRadarTarget) -> dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "label": row.label,
        "normalized_value": row.normalized_value,
        "provider_refs": _json_load(row.provider_refs_json, {}),
        "config": _json_load(row.config_json, {}),
        "enabled": bool(row.enabled),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def create_target(
    db: Session,
    *,
    kind: str,
    label: str,
    normalized_value: str,
    provider_refs: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    enabled: bool = False,
) -> ChannelRadarTarget:
    kind = str(kind or "").strip().lower()
    label = " ".join(str(label or "").split()).strip()
    value = " ".join(str(normalized_value or "").split()).strip()
    if kind not in {"account", "keyword"}:
        raise ValueError("目标类型只支持账号跟踪或关键词搜索")
    if not label or len(label) > 240:
        raise ValueError("目标名称必须为 1 到 240 个字符")
    if not value or len(value) > 1000:
        raise ValueError("账号标识或搜索词必须为 1 到 1000 个字符")
    refs = provider_refs if isinstance(provider_refs, dict) else {}
    clean_refs: dict[str, str] = {}
    for provider_id, ref in refs.items():
        if provider_id not in PROVIDER_CLASSES:
            raise ValueError(f"未知来源标识: {provider_id}")
        if isinstance(ref, dict):
            ref_value = ref.get("account_ref") or ref.get("account_id") or ref.get("username")
        else:
            ref_value = ref
        text = " ".join(str(ref_value or "").split()).strip()
        if text:
            if len(text) > 512:
                raise ValueError("来源账号标识不能超过 512 个字符")
            clean_refs[provider_id] = text
    if kind == "account" and not clean_refs:
        raise ValueError("账号目标至少需要填写一个来源专用账号标识")
    if kind == "keyword" and clean_refs:
        raise ValueError("关键词目标不需要来源专用账号标识")
    count = db.query(func.count(ChannelRadarTarget.id)).scalar() or 0
    if count >= int(load_config().get("max_targets") or 15):
        raise ValueError("已达到试点目标数量上限")
    clean_config = config if isinstance(config, dict) else {}
    if kind == "keyword":
        excludes = clean_config.get("exclude_terms") or []
        synonyms = clean_config.get("synonyms") or []
        if not isinstance(excludes, list) or len(excludes) > 3:
            raise ValueError("排除词最多设置 3 个")
        if not isinstance(synonyms, list) or len(synonyms) > 3:
            raise ValueError("同义表达最多设置 3 个")
        clean_synonyms = list(dict.fromkeys(
            " ".join(str(value).split()).strip()[:100]
            for value in synonyms
            if str(value).strip()
        ))
        clean_config = {
            "exclude_terms": list(dict.fromkeys(
                " ".join(str(v).split()).strip()[:80] for v in excludes if str(v).strip()
            )),
            "synonyms": clean_synonyms,
        }
    else:
        clean_config = {}
    row = ChannelRadarTarget(
        kind=kind,
        label=label,
        normalized_value=value,
        provider_refs_json=json.dumps(clean_refs, ensure_ascii=False),
        config_json=json.dumps(clean_config, ensure_ascii=False),
        enabled=bool(enabled),
    )
    db.add(row)
    db.flush()
    return row


def update_target(db: Session, target: ChannelRadarTarget, payload: dict[str, Any]) -> ChannelRadarTarget:
    if "label" in payload:
        label = " ".join(str(payload["label"] or "").split()).strip()
        if not label or len(label) > 240:
            raise ValueError("目标名称必须为 1 到 240 个字符")
        target.label = label
    if "normalized_value" in payload:
        value = " ".join(str(payload["normalized_value"] or "").split()).strip()
        if not value or len(value) > 1000:
            raise ValueError("账号标识或搜索词必须为 1 到 1000 个字符")
        target.normalized_value = value
    if "provider_refs" in payload:
        refs = payload["provider_refs"]
        if not isinstance(refs, dict):
            raise ValueError("provider_refs 必须是对象")
        clean: dict[str, str] = {}
        for provider_id, value in refs.items():
            if provider_id not in PROVIDER_CLASSES:
                raise ValueError(f"未知来源标识: {provider_id}")
            if isinstance(value, dict):
                value = value.get("account_ref") or value.get("account_id") or value.get("username")
            text_value = " ".join(str(value or "").split()).strip()
            if text_value:
                clean[provider_id] = text_value[:512]
        if target.kind == "account" and not clean:
            raise ValueError("账号目标至少需要填写一个来源专用账号标识")
        target.provider_refs_json = json.dumps(clean, ensure_ascii=False)
    if "config" in payload:
        config = payload["config"]
        if not isinstance(config, dict):
            raise ValueError("config 必须是对象")
        if target.kind == "keyword":
            excludes = config.get("exclude_terms") or []
            synonyms = config.get("synonyms") or []
            if not isinstance(excludes, list) or len(excludes) > 3:
                raise ValueError("排除词最多设置 3 个")
            if not isinstance(synonyms, list) or len(synonyms) > 3:
                raise ValueError("同义表达最多设置 3 个")
            cleaned = {
                "exclude_terms": list(dict.fromkeys(
                    " ".join(str(value).split()).strip()[:80]
                    for value in excludes if str(value).strip()
                )),
                "synonyms": list(dict.fromkeys(
                    " ".join(str(value).split()).strip()[:100]
                    for value in synonyms if str(value).strip()
                )),
            }
            target.config_json = json.dumps(cleaned, ensure_ascii=False)
    if "enabled" in payload:
        if not isinstance(payload["enabled"], bool):
            raise ValueError("enabled 必须是布尔值")
        target.enabled = payload["enabled"]
    target.updated_at = datetime.utcnow()
    db.flush()
    return target


def enqueue_probes(db: Session, target_ids: list[str] | None = None) -> dict[str, Any]:
    cfg = load_config()
    if not bool(cfg.get("enabled")):
        raise ValueError("请先启用视频号雷达试点")
    query = db.query(ChannelRadarTarget)
    if target_ids:
        query = query.filter(ChannelRadarTarget.id.in_([str(item) for item in target_ids]))
    else:
        query = query.filter(ChannelRadarTarget.enabled.is_(True))
    targets = query.order_by(ChannelRadarTarget.created_at.asc()).all()
    if not targets:
        raise ValueError("没有可采样的目标")
    group_id = uuid.uuid4().hex
    created = 0
    for target in targets:
        if not target.enabled and not target_ids:
            continue
        refs = _json_load(target.provider_refs_json, {})
        for provider_id, provider_cfg in (cfg.get("providers") or {}).items():
            if provider_id not in PROVIDER_CLASSES or not provider_cfg.get("enabled"):
                continue
            if not has_provider_api_key(provider_id):
                continue
            input_data: dict[str, str] = {}
            if target.kind == "account":
                account_ref = refs.get(provider_id)
                if not account_ref:
                    continue
                input_data["account_ref"] = str(account_ref)
                run_kind = "account_videos"
            else:
                target_config = _json_load(target.config_json, {})
                expressions = [target.normalized_value] + [
                    str(value).strip()
                    for value in (target_config.get("synonyms") or [])
                    if str(value).strip()
                ]
                input_data["query"] = expressions[0]
                input_data["expression_index"] = 0
                input_data["expressions"] = expressions
                run_kind = "keyword_search"
            estimated = provider_cfg.get("estimated_unit_cost_usd")
            if estimated is None or float(estimated) <= 0:
                continue
            if target.kind == "keyword":
                expressions = [target.normalized_value] + [
                    str(value).strip()
                    for value in (_json_load(target.config_json, {}).get("synonyms") or [])
                    if str(value).strip()
                ]
                run_inputs = [
                    {
                        "query": expressions[0],
                        "expressions": expressions[:4],
                        "expression_index": 0,
                        "sort_mode": "hot" if provider_id == "tikhub" else "provider_default",
                    }
                ]
            else:
                run_inputs = [{**input_data, "sort_mode": "likes_desc_returned_page"}]
            for run_input in run_inputs:
                db.add(
                    ChannelRadarProbeRun(
                        group_id=group_id,
                        target_id=target.id,
                        kind=run_kind,
                        provider_id=provider_id,
                        status="pending",
                        estimated_amount=float(estimated),
                        charge_state="pending",
                        input_json=json.dumps(run_input, ensure_ascii=False),
                    )
                )
                created += 1
    if created == 0:
        raise ValueError("没有可运行的来源，请检查来源开关、API 凭据和单次费用估算")
    return {"group_id": group_id, "queued_count": created}


def enqueue_account_resolution(db: Session, query: str) -> dict[str, Any]:
    cfg = load_config()
    if not bool(cfg.get("enabled")):
        raise ValueError("请先启用视频号雷达试点")
    provider_cfg = _provider_config(cfg, "anydata")
    if not provider_cfg.get("enabled") or not has_provider_api_key("anydata"):
        raise ValueError("请先启用 AnyData 并配置 API 密钥")
    estimate = provider_cfg.get("estimated_unit_cost_usd")
    if estimate is None or float(estimate) <= 0:
        raise ValueError("请先填写 AnyData 单次调用费用估算")
    group_id = uuid.uuid4().hex
    row = ChannelRadarProbeRun(
        group_id=group_id,
        target_id=None,
        kind="account_resolve",
        provider_id="anydata",
        status="pending",
        estimated_amount=float(estimate),
        charge_state="pending",
        input_json=json.dumps({"query": query[:240]}, ensure_ascii=False),
    )
    db.add(row)
    db.flush()
    return {"group_id": group_id, "run_id": row.id, "queued_count": 1}


def enqueue_video_detail(db: Session, observation_id: str) -> dict[str, Any]:
    """Queue one explicitly requested, budgeted TikHub detail lookup."""
    observation = db.query(ChannelRadarObservation).filter_by(id=observation_id).first()
    if observation is None:
        raise ValueError("作品观测记录不存在")
    if observation.provider_id != "tikhub":
        raise ValueError("只有 TikHub 搜索结果支持详情补充")
    refs = _json_load(observation.source_refs_json, {})
    export_id = str(refs.get("tikhub_export_id") or "").strip()
    feed_nonce_id = str(refs.get("tikhub_feed_nonce_id") or "").strip()
    if not export_id:
        raise ValueError("详情补充需要搜索结果中的 exportId，请重新执行搜索")

    cfg = load_config()
    if not cfg.get("enabled"):
        raise ValueError("请先启用视频号雷达试点")
    provider_cfg = _provider_config(cfg, "tikhub")
    if not provider_cfg.get("enabled") or not has_provider_api_key("tikhub"):
        raise ValueError("请先启用 TikHub 并配置 API Key")
    estimate = provider_cfg.get("estimated_unit_cost_usd")
    if estimate is None or float(estimate) <= 0:
        raise ValueError("请先设置 TikHub 单次详情调用费用估算")

    active = db.query(ChannelRadarProbeRun).filter(
        ChannelRadarProbeRun.kind == "video_detail",
        ChannelRadarProbeRun.provider_id == "tikhub",
        ChannelRadarProbeRun.status.in_(("pending", "running")),
    ).all()
    for run in active:
        if _json_load(run.input_json, {}).get("observation_id") == observation_id:
            return {"run_id": run.id, "group_id": run.group_id, "status": run.status, "already_queued": True}

    run = ChannelRadarProbeRun(
        group_id=uuid.uuid4().hex,
        target_id=observation.target_id,
        kind="video_detail",
        provider_id="tikhub",
        status="pending",
        estimated_amount=float(estimate),
        charge_state="pending",
        input_json=json.dumps(
            {
                "observation_id": observation.id,
                "export_id": export_id,
                "feed_nonce_id": feed_nonce_id or None,
            },
            ensure_ascii=False,
        ),
    )
    db.add(run)
    db.flush()
    return {"run_id": run.id, "group_id": run.group_id, "status": run.status, "already_queued": False}


def enqueue_video_download(db: Session, observation_id: str) -> dict[str, Any]:
    """Queue a budgeted detail lookup followed by in-memory media decrypting."""
    observation = db.query(ChannelRadarObservation).filter_by(id=observation_id).first()
    if observation is None:
        raise ValueError("作品观测记录不存在")
    if observation.provider_id != "tikhub":
        raise ValueError("只有 TikHub 作品支持视频下载")
    refs = _json_load(observation.source_refs_json, {})
    export_id = str(refs.get("tikhub_export_id") or "").strip()
    feed_nonce_id = str(refs.get("tikhub_feed_nonce_id") or "").strip()
    if not export_id:
        raise ValueError("视频下载需要搜索结果中的 exportId；搜索的 exportId 为短时引用，请重新搜索后再下载")

    from services.wechat_channels_download.service import cached_download_link_for_source

    cached_link = cached_download_link_for_source(observation.id)
    if cached_link:
        return {"cached": True, "download": cached_link}

    cfg = load_config()
    if not cfg.get("enabled"):
        raise ValueError("请先启用视频号雷达试点")
    provider_cfg = _provider_config(cfg, "tikhub")
    if not provider_cfg.get("enabled") or not has_provider_api_key("tikhub"):
        raise ValueError("请先启用 TikHub 并配置 API Key")
    estimate = provider_cfg.get("estimated_unit_cost_usd")
    if estimate is None or float(estimate) <= 0:
        raise ValueError("请先设置 TikHub 单次详情调用费用估算")

    active = db.query(ChannelRadarProbeRun).filter(
        ChannelRadarProbeRun.kind == "video_download",
        ChannelRadarProbeRun.provider_id == "tikhub",
        ChannelRadarProbeRun.status.in_(("pending", "running")),
    ).all()
    for run in active:
        if _json_load(run.input_json, {}).get("observation_id") == observation_id:
            return {"run_id": run.id, "group_id": run.group_id, "status": run.status, "already_queued": True}

    run = ChannelRadarProbeRun(
        group_id=uuid.uuid4().hex,
        target_id=observation.target_id,
        kind="video_download",
        provider_id="tikhub",
        status="pending",
        estimated_amount=float(estimate),
        charge_state="pending",
        input_json=json.dumps(
            {
                "observation_id": observation.id,
                "export_id": export_id,
                "feed_nonce_id": feed_nonce_id or None,
            },
            ensure_ascii=False,
        ),
    )
    db.add(run)
    db.flush()
    return {"run_id": run.id, "group_id": run.group_id, "status": run.status, "already_queued": False}


def _beijing_day_start_utc_naive() -> datetime:
    local_now = datetime.now(BEIJING_TZ)
    local_start = datetime.combine(local_now.date(), time.min, tzinfo=BEIJING_TZ)
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


def provider_usage(db: Session, provider_id: str) -> dict[str, Any]:
    start = _beijing_day_start_utc_naive()
    attempted = db.query(func.count(ChannelRadarProbeRun.id)).filter(
        ChannelRadarProbeRun.provider_id == provider_id,
        ChannelRadarProbeRun.request_attempted.is_(True),
        ChannelRadarProbeRun.started_at >= start,
    ).scalar() or 0
    spent = db.query(
        func.coalesce(func.sum(ChannelRadarProbeRun.billed_amount), 0.0)
    ).filter(
        ChannelRadarProbeRun.provider_id == provider_id,
        ChannelRadarProbeRun.request_attempted.is_(True),
        ChannelRadarProbeRun.started_at >= start,
    ).scalar() or 0.0
    # Unknown and estimated charges already reserve the configured estimate in billed_amount.
    return {"calls_used": int(attempted), "spend_reserved_usd": round(float(spent), 4)}


def _block_run(db: Session, run: ChannelRadarProbeRun, reason: str) -> None:
    run.status = "budget_blocked"
    run.error_code = "budget_limit"
    run.error_message = reason[:500]
    run.finished_at = datetime.utcnow()
    run.charge_state = "not_charged"
    run.billed_amount = 0.0
    db.commit()


def _claim_pending_run(session_factory) -> tuple[str, str] | None:
    with session_factory() as db:
        row = (
            db.query(ChannelRadarProbeRun)
            .filter(ChannelRadarProbeRun.status == "pending")
            .order_by(ChannelRadarProbeRun.created_at.asc())
            .first()
        )
        if row is None:
            return None
        run_id = row.id
        now = datetime.utcnow()
        claimed = (
            db.query(ChannelRadarProbeRun)
            .filter(ChannelRadarProbeRun.id == run_id, ChannelRadarProbeRun.status == "pending")
            .update(
                {ChannelRadarProbeRun.status: "running", ChannelRadarProbeRun.started_at: now},
                synchronize_session=False,
            )
        )
        db.commit()
        return (run_id, row.provider_id) if claimed else None


def _finish_error(
    session_factory,
    run_id: str,
    error: Exception,
    *,
    estimated: float | None,
    http_status: int | None = None,
) -> None:
    with session_factory() as db:
        run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
        if run is None:
            return
        run.status = "failed"
        run.error_code = getattr(error, "code", "provider_error")[:80]
        run.error_message = str(error)[:500]
        run.http_status = getattr(error, "http_status", None) or http_status
        run.finished_at = datetime.utcnow()
        charged = getattr(error, "charged", None)
        amount = getattr(error, "billed_amount", None)
        if charged is False or getattr(error, "code", "") in {
            "credential_missing", "pilot_disabled", "provider_disabled", "unsupported"
        }:
            run.charge_state = "not_charged"
            run.billed_amount = 0.0
        elif amount is not None:
            run.charge_state = "actual"
            run.billed_amount = max(0.0, float(amount))
        elif charged is True:
            run.charge_state = "estimated"
            run.billed_amount = estimated
        else:
            run.charge_state = "unconfirmed"
            run.billed_amount = estimated
        log_context = {
            "group_id": run.group_id,
            "target_id": run.target_id,
            "provider_id": run.provider_id,
            "kind": run.kind,
        }
        db.commit()
    logger.warning(
        "Channel radar request failed run_id=%s group_id=%s target_id=%s provider_id=%s kind=%s error_code=%s http_status=%s error_type=%s",
        run_id,
        log_context["group_id"],
        log_context["target_id"],
        log_context["provider_id"],
        log_context["kind"],
        getattr(error, "code", "provider_error"),
        getattr(error, "http_status", None) or http_status,
        type(error).__name__,
    )


def process_one_pending_run(session_factory) -> bool:
    claimed = _claim_pending_run(session_factory)
    if claimed is None:
        return False
    run_id, provider_id = claimed
    with session_factory() as db:
        run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
        if run is None:
            return True
        kind = run.kind
        group_id = run.group_id
        target_id = run.target_id
        target = db.query(ChannelRadarTarget).filter_by(id=run.target_id).first() if run.target_id else None
        input_data = _json_load(run.input_json, {})
        estimated = run.estimated_amount
        start_at = run.started_at or datetime.utcnow()

    logger.info(
        "Channel radar request started run_id=%s group_id=%s target_id=%s provider_id=%s kind=%s expression_index=%s query_length=%s input_fields=%s",
        run_id,
        group_id,
        target_id,
        provider_id,
        kind,
        input_data.get("expression_index"),
        len(str(input_data.get("query") or "")),
        sorted(input_data),
    )

    cfg = load_config()
    try:
        provider = _provider(provider_id, cfg=cfg)
    except ProviderError as exc:
        _finish_error(session_factory, run_id, exc, estimated=estimated)
        return True

    # Reserve an estimated charge before issuing a potentially billable request.
    with session_factory() as db:
        run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
        provider_cfg = _provider_config(cfg, provider_id)
        # SQLite has no row-level SELECT lock. A no-op write obtains its RESERVED
        # lock before the usage snapshot, so concurrent workers serialize budget
        # reservations. PostgreSQL/MySQL also benefit from the write lock on the
        # claimed run row while this transaction commits the reservation.
        db.execute(
            text(
                "UPDATE channel_radar_probe_runs "
                "SET started_at = started_at WHERE id = :run_id"
            ),
            {"run_id": run_id},
        )
        usage = provider_usage(db, provider_id)
        max_calls = int(provider_cfg.get("max_daily_calls") or 0)
        max_spend = float(provider_cfg.get("max_daily_spend_usd") or 0)
        estimate = float(estimated or 0)
        if usage["calls_used"] >= max_calls:
            _block_run(db, run, "已达到来源每日调用上限")
            provider.close()
            return True
        if estimate <= 0 or usage["spend_reserved_usd"] + estimate > max_spend:
            _block_run(db, run, "预计费用会超过来源每日费用上限")
            provider.close()
            return True
        run.billed_amount = estimate
        run.charge_state = "unconfirmed"
        run.request_attempted = True
        db.commit()

    import time as time_module

    started = time_module.monotonic()
    download_result: dict[str, Any] | None = None
    try:
        if kind == "account_resolve":
            page = provider.search_accounts(str(input_data.get("query") or ""))
        elif kind == "account_videos":
            page = provider.list_account_videos(str(input_data.get("account_ref") or ""), limit=15)
            # TikHub's account-video endpoint is chronological and exposes no
            # sort parameter. Rank the returned page by likes to put its hottest
            # items first while keeping the scope of that ranking explicit.
            page.items.sort(key=_raw_like_count, reverse=True)
        elif kind == "keyword_search":
            page = provider.search_videos(str(input_data.get("query") or ""), limit=10)
        elif kind == "video_detail" and provider_id == "tikhub":
            page = provider.fetch_video_detail(
                export_id=str(input_data.get("export_id") or ""),
                feed_nonce_id=str(input_data.get("feed_nonce_id") or "") or None,
            )
        elif kind == "video_download" and provider_id == "tikhub":
            page = provider.fetch_video_detail(
                export_id=str(input_data.get("export_id") or ""),
                feed_nonce_id=str(input_data.get("feed_nonce_id") or "") or None,
            )
            if not page.items:
                raise ProviderError(
                    "video_detail_empty", "TikHub 详情响应中没有可下载的作品", charged=True
                )
            from services.wechat_channels_download.service import prepare_download_for_detail

            download_path, download_meta = prepare_download_for_detail(
                page.items[0], source_key=str(input_data.get("observation_id") or "")
            )
            download_result = {
                "file_id": download_path.stem,
                "title": download_meta.get("title") or "",
                "file_size": download_meta.get("file_size") or download_path.stat().st_size,
                "filename": download_meta.get("filename") or f"{download_path.stem}.mp4",
            }
        else:
            raise ProviderError("invalid_run_kind", "未知采样任务类型", charged=False)
    except Exception as exc:
        provider.close()
        _finish_error(session_factory, run_id, exc, estimated=estimated)
        return True
    finally:
        # `close` is safe to call repeatedly and avoids retaining API clients in the worker.
        try:
            provider.close()
        except Exception:
            pass

    elapsed_ms = int((time_module.monotonic() - started) * 1000)
    normalization_missing_counts: dict[str, int] = {}
    with session_factory() as db:
        run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
        if run is None:
            return True
        if page.charged is False:
            run.charge_state = "not_charged"
            run.billed_amount = 0.0
        elif page.billed_amount is not None:
            run.charge_state = "actual"
            run.billed_amount = max(0.0, float(page.billed_amount))
        elif page.charged is True:
            run.charge_state = "estimated"
            run.billed_amount = estimated
        else:
            run.charge_state = "unconfirmed"
            run.billed_amount = estimated
        run.http_status = page.http_status
        run.latency_ms = elapsed_ms
        run.result_count = len(page.items)
        run.finished_at = datetime.utcnow()
        run.status = "succeeded"
        run.error_code = None
        run.error_message = None
        completed_group_id = run.group_id
        completed_target_id = run.target_id
        completed_charge_state = run.charge_state
        completed_reserved_amount = run.billed_amount
        if kind == "account_resolve":
            accounts = [normalize_account(item, provider_id=provider_id) for item in page.items[:20]]
            run.result_summary_json = json.dumps(
                {
                    "accounts": accounts,
                    "provider_response_shape": page.response_shape,
                },
                ensure_ascii=False,
            )
        elif kind in {"video_detail", "video_download"}:
            observation_id = str(input_data.get("observation_id") or "")
            observation = db.query(ChannelRadarObservation).filter_by(id=observation_id).first()
            updated_fields: list[str] = []
            missing_detail_fields: list[str] = []
            if observation is not None and page.items:
                normalized = normalize_video(page.items[0], provider_id=provider_id)
                missing_detail_fields = [
                    field_name
                    for field_name, state in normalized["field_availability"].items()
                    if state.get("state") == "missing"
                ]
                for field_name in missing_detail_fields:
                    normalization_missing_counts[field_name] = 1
                availability = _json_load(observation.field_availability_json, {})
                for key, column in (
                    ("platform_video_id", "platform_video_id"),
                    ("canonical_url", "canonical_url"),
                    ("platform_account_id", "platform_account_id"),
                    ("account_name", "account_name"),
                    ("title", "title"),
                    ("published_at", "published_at"),
                ):
                    value = normalized.get(key)
                    if value is not None:
                        setattr(observation, column, value)
                        availability[key] = {"state": "available"}
                        updated_fields.append(key)
                metrics = _json_load(observation.metrics_json, {})
                detail_metrics = normalized.get("metrics") or {}
                for key, value in detail_metrics.items():
                    if value is None:
                        continue
                    metrics[key] = value
                    availability[key] = {"state": "available"}
                    updated_fields.append(f"metrics.{key}")
                observation.metrics_json = json.dumps(metrics, ensure_ascii=False)
                observation.field_availability_json = json.dumps(availability, ensure_ascii=False)
                refs = _json_load(observation.source_refs_json, {})
                refs["tikhub_detail_fetched_at"] = datetime.utcnow().isoformat(timespec="seconds") + "Z"
                for key in ("short_title", "description", "summary", "tags"):
                    value = normalized["source_refs"].get(key)
                    if value and refs.get(key) != value:
                        refs[key] = value
                        updated_fields.append(key)
                if normalized.get("cover_url") and refs.get("tikhub_cover_url") != normalized["cover_url"]:
                    refs["tikhub_cover_url"] = normalized["cover_url"]
                    updated_fields.append("cover_url")
                observation.source_refs_json = json.dumps(refs, ensure_ascii=False)
            run.result_summary_json = json.dumps(
                {
                    "observation_id": observation_id,
                    "updated_fields": updated_fields,
                    "missing_detail_fields": missing_detail_fields,
                    "observation_found": observation is not None,
                    "provider_response_shape": page.response_shape,
                    **(download_result or {}),
                },
                ensure_ascii=False,
            )
        else:
            target_id = target.id if target else None
            target_config = _json_load(target.config_json, {}) if target else {}
            exclude_terms = [
                str(value).casefold()
                for value in (target_config.get("exclude_terms") or [])
                if str(value).strip()
            ]
            expression_index = int(input_data.get("expression_index") or 0)
            expression = str(input_data.get("query") or (target.normalized_value if target else ""))
            duplicate_count = 0
            run_video_ids: set[str] = set()
            run.result_summary_json = json.dumps(
                {
                    "unavailable_fields": page.unavailable_fields,
                    "search_expression": expression,
                    "expression_index": expression_index,
                    "duplicate_count": 0,
                }, ensure_ascii=False
            )
            for item in page.items[:15]:
                normalized = normalize_video(
                    item, provider_id=provider_id, unavailable_fields=page.unavailable_fields
                )
                for field_name, availability in normalized["field_availability"].items():
                    if availability.get("state") == "missing":
                        normalization_missing_counts[field_name] = (
                            normalization_missing_counts.get(field_name, 0) + 1
                        )
                video_id = normalized["platform_video_id"]
                if video_id and video_id in run_video_ids:
                    duplicate_count += 1
                    continue
                if video_id:
                    run_video_ids.add(video_id)
                first_seen = run_id
                if video_id:
                    previous = (
                        db.query(ChannelRadarObservation)
                        .filter(
                            ChannelRadarObservation.provider_id == provider_id,
                            ChannelRadarObservation.platform_video_id == video_id,
                        )
                        .order_by(ChannelRadarObservation.observed_at.asc())
                        .first()
                    )
                    if previous:
                        first_seen = previous.first_seen_run_id
                observation = ChannelRadarObservation(
                    probe_run_id=run_id,
                    first_seen_run_id=first_seen,
                    target_id=target_id,
                    provider_id=provider_id,
                    platform_video_id=video_id,
                    canonical_url=normalized["canonical_url"],
                    platform_account_id=normalized["platform_account_id"],
                    account_name=normalized["account_name"],
                    title=normalized["title"],
                    published_at=normalized["published_at"],
                    metrics_json=json.dumps(normalized["metrics"], ensure_ascii=False),
                    field_availability_json=json.dumps(
                        normalized["field_availability"], ensure_ascii=False
                    ),
                    source_refs_json=json.dumps(
                        normalized.get("source_refs") or {}, ensure_ascii=False
                    ),
                    filter_flags_json=json.dumps(
                        {
                            "excluded_terms_hit": [
                                term for term in exclude_terms
                                if term in ((normalized["title"] or "") + " " + (normalized["account_name"] or "")).casefold()
                            ]
                        },
                        ensure_ascii=False,
                    ),
                )
                db.add(observation)
            run.result_summary_json = json.dumps(
                {
                    "unavailable_fields": page.unavailable_fields,
                    "search_expression": expression,
                    "expression_index": expression_index,
                    "sort_mode": input_data.get("sort_mode"),
                    "duplicate_count": duplicate_count,
                    "normalization_missing_counts": normalization_missing_counts,
                    "provider_response_shape": page.response_shape,
                }, ensure_ascii=False
            )
        db.commit()
    logger.info(
        "Channel radar request completed run_id=%s group_id=%s target_id=%s provider_id=%s kind=%s http_status=%s latency_ms=%s result_count=%s normalization_missing_counts=%s response_shape=%s charge_state=%s reserved_amount=%s",
        run_id,
        completed_group_id,
        completed_target_id,
        provider_id,
        kind,
        page.http_status,
        elapsed_ms,
        len(page.items),
        normalization_missing_counts,
        page.response_shape,
        completed_charge_state,
        completed_reserved_amount,
    )
    if kind == "keyword_search":
        expressions = input_data.get("expressions") or []
        next_index = int(input_data.get("expression_index") or 0) + 1
        if next_index < len(expressions):
            with session_factory() as db:
                provider_cfg = _provider_config(load_config(), provider_id)
                run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
                db.add(
                    ChannelRadarProbeRun(
                        group_id=run.group_id,
                        target_id=target.id if target else None,
                        kind="keyword_search",
                        provider_id=provider_id,
                        status="pending",
                        estimated_amount=float(provider_cfg.get("estimated_unit_cost_usd") or estimated or 0),
                        charge_state="pending",
                        input_json=json.dumps(
                            {
                                "query": expressions[next_index],
                                "expressions": expressions,
                                "expression_index": next_index,
                                "sort_mode": "hot" if provider_id == "tikhub" else "provider_default",
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                db.commit()
    return True


def enqueue_scheduled_runs(db: Session) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("enabled"):
        return {"queued_count": 0, "reason": "pilot_disabled"}
    targets = db.query(ChannelRadarTarget).filter(ChannelRadarTarget.enabled.is_(True)).all()
    queued = 0
    for target in targets:
        # A schedule tick must not create a second batch while this target is still queued.
        active = db.query(ChannelRadarProbeRun.id).filter(
            ChannelRadarProbeRun.target_id == target.id,
            ChannelRadarProbeRun.status.in_(("pending", "running")),
        ).first()
        if active:
            continue
        result = enqueue_probes(db, [target.id])
        queued += int(result["queued_count"])
    return {"queued_count": queued}


def list_targets(db: Session) -> list[dict[str, Any]]:
    rows = db.query(ChannelRadarTarget).order_by(ChannelRadarTarget.created_at.desc()).all()
    return [serialize_target(row) for row in rows]


def _video_download_run_link(run: ChannelRadarProbeRun) -> dict[str, str]:
    if run.kind != "video_download" or run.status != "succeeded":
        return {}
    summary = _json_load(run.result_summary_json, {})
    file_id = str(summary.get("file_id") or "")
    if not file_id:
        return {}
    from services.wechat_channels_download.service import build_public_download_path, get_cached_video_by_file_id
    from services.wechat_channels_download.tokens import issue_download_token

    try:
        cached = get_cached_video_by_file_id(file_id)
    except Exception as exc:
        logger.warning(
            "Failed to read cached video for channel radar run {}: {}",
            run.id,
            type(exc).__name__,
        )
        return {}
    if not cached:
        return {}
    _video_path, meta = cached
    return {
        "download_url": build_public_download_path(issue_download_token(file_id).encode()),
        "download_filename": str(meta.get("filename") or summary.get("filename") or f"{file_id}.mp4"),
    }


def list_runs(db: Session, *, limit: int = 100) -> list[dict[str, Any]]:
    rows = (
        db.query(ChannelRadarProbeRun, ChannelRadarTarget.label)
        .outerjoin(ChannelRadarTarget, ChannelRadarTarget.id == ChannelRadarProbeRun.target_id)
        .order_by(ChannelRadarProbeRun.created_at.desc())
        .limit(max(1, min(200, int(limit))))
        .all()
    )
    items: list[dict[str, Any]] = []
    for run, label in rows:
        input_data = _json_load(run.input_json, {})
        items.append({
            "id": run.id,
            "group_id": run.group_id,
            "target_id": run.target_id,
            "target_label": label or input_data.get("query", "账号查询"),
            "kind": run.kind,
            "provider_id": run.provider_id,
            "expression_index": int(input_data.get("expression_index") or 0),
            "search_expression": input_data.get("query"),
            "sort_mode": input_data.get("sort_mode"),
            "expression_count": len(input_data.get("expressions") or []),
            "status": run.status,
            "created_at": run.created_at,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "http_status": run.http_status,
            "latency_ms": run.latency_ms,
            "result_count": run.result_count,
            "billed_amount": run.billed_amount,
            "estimated_amount": run.estimated_amount,
            "charge_state": run.charge_state,
            "currency": run.currency,
            "error_code": run.error_code,
            "error_message": run.error_message,
            "observation_id": (
                input_data.get("observation_id") if run.kind == "video_download" else None
            ),
            **_video_download_run_link(run),
        })
    return items


def run_detail(db: Session, run_id: str) -> dict[str, Any] | None:
    run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
    if run is None:
        return None
    summary = _json_load(run.result_summary_json, {})
    download_info = _video_download_run_link(run)
    if download_info:
        summary["download_url"] = download_info["download_url"]
    result = {
        "id": run.id,
        "group_id": run.group_id,
        "kind": run.kind,
        "provider_id": run.provider_id,
        "status": run.status,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "result_count": run.result_count,
        "latency_ms": run.latency_ms,
        "billed_amount": run.billed_amount,
        "charge_state": run.charge_state,
        "error_code": run.error_code,
        "error_message": run.error_message,
        "summary": summary,
    }
    if run.kind != "account_resolve":
        rows = (
            db.query(ChannelRadarObservation)
            .filter(ChannelRadarObservation.probe_run_id == run.id)
            .order_by(ChannelRadarObservation.observed_at.desc())
            .all()
        )
        labels = {
            item.observation_id: item
            for item in db.query(ChannelRadarLabel)
            .filter(ChannelRadarLabel.observation_id.in_([row.id for row in rows] or [""]))
            .all()
        }
        result["observations"] = [
            {
                "id": row.id,
                "provider_id": row.provider_id,
                "platform_video_id": row.platform_video_id,
                "canonical_url": row.canonical_url,
                **_public_video_fields(row),
                "platform_account_id": row.platform_account_id,
                "account_name": row.account_name,
                "title": row.title,
                "published_at": row.published_at,
                "observed_at": row.observed_at,
                "metrics": _json_load(row.metrics_json, {}),
                "field_availability": _json_load(row.field_availability_json, {}),
                "filter_flags": _json_load(row.filter_flags_json, {}),
                "labels": {
                    label.label_type: {
                        "value": label.label_value,
                        "reason": label.reason,
                        "reviewer": label.reviewer,
                        "updated_at": label.updated_at,
                    }
                    for label in ([labels[row.id]] if row.id in labels else [])
                },
            }
            for row in rows
        ]
    return result


def retry_run(db: Session, run_id: str) -> dict[str, Any]:
    run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).first()
    if run is None:
        raise ValueError("采样记录不存在")
    if run.status not in {"failed", "budget_blocked"}:
        raise ValueError("只有失败或被限额阻止的采样任务可以重试")
    cfg = load_config()
    provider_cfg = _provider_config(cfg, run.provider_id)
    if not cfg.get("enabled") or not provider_cfg.get("enabled"):
        raise ValueError("请先启用试点和对应来源")
    if not has_provider_api_key(run.provider_id):
        raise ValueError("来源 API 密钥未配置")
    estimate = provider_cfg.get("estimated_unit_cost_usd")
    if estimate is None or float(estimate) <= 0:
        raise ValueError("请先设置来源单次调用费用估算")
    if run.target_id and not db.query(ChannelRadarTarget.id).filter_by(id=run.target_id).first():
        raise ValueError("原目标已删除，无法重试")
    retry = ChannelRadarProbeRun(
        group_id=uuid.uuid4().hex,
        target_id=run.target_id,
        kind=run.kind,
        provider_id=run.provider_id,
        status="pending",
        estimated_amount=float(estimate),
        charge_state="pending",
        input_json=run.input_json,
        config_version="pilot-v1-retry",
    )
    db.add(retry)
    db.flush()
    return {"run_id": retry.id, "group_id": retry.group_id, "status": retry.status}


def _observation_query(
    db: Session,
    *,
    kind: str | None = None,
    provider_id: str | None = None,
    target_id: str | None = None,
    status: str | None = None,
):
    query = db.query(ChannelRadarObservation, ChannelRadarTarget.kind, ChannelRadarTarget.label).outerjoin(
        ChannelRadarTarget, ChannelRadarTarget.id == ChannelRadarObservation.target_id
    )
    if kind:
        query = query.filter(ChannelRadarTarget.kind == kind)
    if provider_id:
        query = query.filter(ChannelRadarObservation.provider_id == provider_id)
    if target_id:
        query = query.filter(ChannelRadarObservation.target_id == target_id)
    if status in {"reviewed", "unreviewed"}:
        has_labels = exists().where(ChannelRadarLabel.observation_id == ChannelRadarObservation.id)
        query = query.filter(has_labels if status == "reviewed" else ~has_labels)
    return query


def list_observations(
    db: Session, *, kind: str | None = None, provider_id: str | None = None,
    target_id: str | None = None, status: str | None = None, limit: int = 200,
) -> list[dict[str, Any]]:
    query = _observation_query(db, kind=kind, provider_id=provider_id, target_id=target_id, status=status)
    rows = query.order_by(ChannelRadarObservation.observed_at.desc()).limit(max(1, min(500, limit))).all()
    return _serialize_observations(db, rows)


def _json_field(db: Session, column, key: str):
    if db.get_bind().dialect.name == "postgresql":
        return cast(column, JSONB)[key].as_string()
    return func.json_extract(column, "$." + key)


def review_observations(
    db: Session, *, kind: str | None, provider_id: str | None, target_id: str | None,
    status: str | None, detail_status: str | None, q: str, date_field: str,
    start: date | None, end: date | None, metric: str, minimum: int | None,
    label: str | None, sort: str, page: int, limit: int,
) -> dict[str, Any]:
    """Page by target and video so matching sources stay together for comparison."""
    obs = ChannelRadarObservation
    query = _observation_query(db, kind=kind, provider_id=provider_id, target_id=target_id, status=status)

    def json_field(column, key):
        return _json_field(db, column, key)

    def metric_value(key):
        return cast(json_field(obs.metrics_json, key), BigInteger)

    fetched = func.nullif(json_field(obs.source_refs_json, "tikhub_detail_fetched_at"), "")
    if detail_status == "fetched":
        query = query.filter(fetched.isnot(None))
    elif detail_status in {"unfetched", "available", "unavailable"}:
        query = query.filter(fetched.is_(None))
        if detail_status != "unfetched":
            export_id = func.nullif(json_field(obs.source_refs_json, "tikhub_export_id"), "")
            available = (obs.provider_id == "tikhub") & export_id.isnot(None)
            query = query.filter(available if detail_status == "available" else ~available)
    if q:
        fields = (
            obs.title, obs.account_name, obs.platform_video_id, obs.platform_account_id, ChannelRadarTarget.label,
            *(json_field(obs.source_refs_json, key) for key in ("short_title", "description", "summary")),
        )
        # Compare decoded tag values, including Unicode escapes in stored JSON.
        if db.get_bind().dialect.name == "postgresql":
            tags = func.jsonb_array_elements_text(cast(obs.source_refs_json, JSONB)["tags"])
        else:
            tags = func.json_each(obs.source_refs_json, "$.tags")
        topics = tags.table_valued("value")
        query = query.filter(or_(
            *(field.icontains(q, autoescape=True) for field in fields),
            exists().select_from(topics).where(topics.c.value.icontains(q, autoescape=True)),
        ))
    timestamp = obs.published_at if date_field == "published" else obs.observed_at
    if start:
        since = datetime.combine(start, time.min, BEIJING_TZ)
        query = query.filter(timestamp >= since.astimezone(timezone.utc).replace(tzinfo=None))
    if end:
        after = datetime.combine(end + timedelta(days=1), time.min, BEIJING_TZ)
        query = query.filter(timestamp < after.astimezone(timezone.utc).replace(tzinfo=None))
    if minimum is not None:
        query = query.filter(metric_value(metric) >= minimum)
    if label:
        label_type, _, value = label.partition(":")
        query = query.filter(exists().where(
            ChannelRadarLabel.observation_id == obs.id, ChannelRadarLabel.label_type == label_type,
            ChannelRadarLabel.label_value == value,
        ))

    # Keep the latest matching sample per source. Never merge unrelated rows without a stable ID.
    group_key = case(
        (obs.target_id.isnot(None) & (obs.platform_video_id != ""), "video:" + obs.target_id + ":" + obs.platform_video_id),
        else_="sample:" + obs.id,
    )
    order = {"observed": obs.observed_at, "published": obs.published_at, "fetched": fetched}.get(sort)
    if order is None:
        order = metric_value(sort)
    newest = [obs.observed_at.desc(), obs.id.desc()]
    if detail_status == "fetched":
        newest.insert(0, fetched.desc())
    ranked = query.with_entities(
        obs.id.label("id"), group_key.label("group_key"), order.label("score"),
        func.row_number().over(partition_by=[group_key, obs.provider_id], order_by=newest).label("pos"),
    ).cte("ranked")
    groups = db.query(
        ranked.c.group_key, func.max(ranked.c.score).label("score"),
    ).filter(ranked.c.pos == 1).group_by(ranked.c.group_key)
    total = groups.count()
    page = min(page, max(1, (total + limit - 1) // limit))
    selected = groups.order_by(
        func.max(ranked.c.score).desc().nulls_last(), ranked.c.group_key,
    ).offset((page - 1) * limit).limit(limit).subquery()
    rows = _observation_query(db).join(ranked, ranked.c.id == obs.id).join(
        selected, selected.c.group_key == ranked.c.group_key,
    ).filter(ranked.c.pos == 1).order_by(
        selected.c.score.desc().nulls_last(), selected.c.group_key, ranked.c.score.desc().nulls_last(), obs.provider_id,
    ).all()
    return {"items": _serialize_observations(db, rows), "total": total, "page": page, "limit": limit}


def _public_video_fields(row: ChannelRadarObservation) -> dict[str, Any]:
    refs = _json_load(row.source_refs_json, {})
    return {
        "cover_url": refs.get("tikhub_cover_url"),
        "can_fetch_detail": bool(row.provider_id == "tikhub" and refs.get("tikhub_export_id")),
        "detail_fetched_at": refs.get("tikhub_detail_fetched_at"),
        "short_title": refs.get("short_title"),
        "description": refs.get("description"),
        "summary": refs.get("summary"),
        "tags": video_topics(
            refs.get("tags"), row.title, refs.get("description"), refs.get("summary"), refs.get("short_title")
        ),
    }


def _download_sources(db: Session, videos):
    obs, run = ChannelRadarObservation, ChannelRadarProbeRun
    return db.query(obs.id, obs.platform_video_id).join(
        run, obs.id == _json_field(db, run.result_summary_json, "observation_id")
    ).filter(
        run.kind == "video_download", run.status == "succeeded", obs.provider_id == "tikhub",
        or_(obs.id.in_(videos.keys()), obs.platform_video_id.in_({v for v in videos.values() if v})),
    ).order_by(run.finished_at.desc())


def radar_reference_key(row: ChannelRadarObservation) -> str:
    return f"tikhub:{row.platform_video_id}" if row.platform_video_id else f"observation:{row.id}"


def cached_reference_video(db: Session, row: ChannelRadarObservation):
    from services.wechat_channels_download.service import cached_source_video

    if row.provider_id == "tikhub":
        for source_id, _ in _download_sources(db, {row.id: row.platform_video_id}):
            path = cached_source_video(source_id)
            if path:
                return path
    return None


def _review_downloads(db: Session, rows) -> dict[str, dict[str, Any]]:
    """Resolve existing downloads in one query, including earlier samples of the same video."""
    from services.wechat_channels_download.service import cached_download_link_for_source

    videos = {row.id: row.platform_video_id for row, _, _ in rows if row.provider_id == "tikhub"}
    if not videos:
        return {}
    records = _download_sources(db, videos)

    def work_key(source_id, video_id):
        return ("video", video_id) if video_id else ("observation", source_id)

    by_video = {}
    for source_id, video_id in records:
        key = work_key(source_id, video_id)
        if by_video.get(key, {}).get("download_url"):
            continue
        try:
            link = cached_download_link_for_source(source_id)
        except OSError:
            logger.warning("Cannot read cached video for observation %s", source_id)
            link = None
        by_video[key] = link or {"cached": False}
    return {oid: by_video[key] for oid, vid in videos.items() if (key := work_key(oid, vid)) in by_video}


def _serialize_observations(db: Session, rows) -> list[dict[str, Any]]:
    from services.viral_ref.jobs import radar_references

    downloads = _review_downloads(db, rows)
    references = radar_references() if downloads else {}
    observation_ids = [row.id for row, _kind, _label in rows]
    target_ids = sorted({row.target_id for row, _kind, _label in rows if row.target_id})
    baseline_by_key: dict[tuple[str, str, str], ChannelRadarBaseline] = {}
    if target_ids:
        baselines = db.query(ChannelRadarBaseline).filter(
            ChannelRadarBaseline.target_id.in_(target_ids)
        ).order_by(ChannelRadarBaseline.observed_at.desc()).all()
        for baseline in baselines:
            if baseline.platform_video_id:
                baseline_by_key.setdefault(
                    (baseline.target_id, "id", baseline.platform_video_id), baseline
                )
            if baseline.canonical_url:
                baseline_by_key.setdefault(
                    (baseline.target_id, "url", baseline.canonical_url), baseline
                )
    labels_by_id: dict[str, dict[str, dict[str, Any]]] = {}
    if observation_ids:
        for item in db.query(ChannelRadarLabel).filter(ChannelRadarLabel.observation_id.in_(observation_ids)).all():
            labels_by_id.setdefault(item.observation_id, {})[item.label_type] = {
                "value": item.label_value,
                "reason": item.reason,
                "reviewer": item.reviewer,
            }
    output = []
    for row, target_kind, target_label in rows:
        labels = labels_by_id.get(row.id, {})
        baseline = None
        if row.target_id and row.platform_video_id:
            baseline = baseline_by_key.get((row.target_id, "id", row.platform_video_id))
        if baseline is None and row.target_id and row.canonical_url:
            baseline = baseline_by_key.get((row.target_id, "url", row.canonical_url))
        output.append(
            {
                "id": row.id,
                "target_id": row.target_id,
                "target_kind": target_kind,
                "target_label": target_label or "已删除目标",
                "download": downloads.get(row.id),
                "reference_id": references.get(radar_reference_key(row)) if row.id in downloads else None,
                "provider_id": row.provider_id,
                "platform_video_id": row.platform_video_id,
                "canonical_url": row.canonical_url,
                **_public_video_fields(row),
                "platform_account_id": row.platform_account_id,
                "account_name": row.account_name,
                "title": row.title,
                "published_at": row.published_at,
                "observed_at": row.observed_at,
                "metrics": _json_load(row.metrics_json, {}),
                "field_availability": _json_load(row.field_availability_json, {}),
                "filter_flags": _json_load(row.filter_flags_json, {}),
                "baseline": (
                    {
                        "id": baseline.id,
                        "metrics": _json_load(baseline.metrics_json, {}),
                        "observed_at": baseline.observed_at,
                    }
                    if baseline else None
                ),
                "labels": labels,
            }
        )
    return output


def save_label(
    db: Session,
    *,
    observation_id: str,
    label_type: str,
    label_value: str,
    reason: str | None = None,
    reviewer: str = "operator",
) -> ChannelRadarLabel:
    allowed = {
        "account_match": {"matched", "not_matched", "uncertain"},
        "relevance": {"relevant", "irrelevant", "uncertain"},
        "candidate_viral": {"above_baseline", "below_baseline", "insufficient_evidence"},
    }
    if label_type not in allowed or label_value not in allowed[label_type]:
        raise ValueError("人工标签类型或取值不受支持")
    observation = db.query(ChannelRadarObservation).filter_by(id=observation_id).first()
    if observation is None:
        raise ValueError("作品观测记录不存在")
    row = (
        db.query(ChannelRadarLabel)
        .filter_by(observation_id=observation_id, label_type=label_type)
        .first()
    )
    if row is None:
        row = ChannelRadarLabel(observation_id=observation_id, label_type=label_type)
        db.add(row)
    row.label_value = label_value
    row.reason = " ".join(str(reason or "").split())[:500] or None
    row.reviewer = " ".join(str(reviewer or "operator").split())[:120] or "operator"
    row.updated_at = datetime.utcnow()
    db.flush()
    return row


def create_baseline(
    db: Session,
    *,
    target_id: str,
    title: str,
    platform_video_id: str | None = None,
    canonical_url: str | None = None,
    platform_account_id: str | None = None,
    account_name: str | None = None,
    published_at: datetime | None = None,
    metrics: dict[str, Any] | None = None,
    reviewer: str = "operator",
    reason: str | None = None,
) -> ChannelRadarBaseline:
    target = db.query(ChannelRadarTarget).filter_by(id=target_id).first()
    if target is None:
        raise ValueError("监控目标不存在")
    if target.kind not in {"account", "keyword"}:
        raise ValueError("仅支持账号或关键词目标的人工基准")
    clean_title = " ".join(str(title or "").split()).strip()
    clean_video_id = " ".join(str(platform_video_id or "").split()).strip() or None
    clean_url = _canonical_channel_url(canonical_url) if canonical_url else None
    if canonical_url and not clean_url:
        raise ValueError("链接必须是微信视频号 HTTPS 作品页，且不能包含查询参数")
    if not clean_title and not clean_video_id and not clean_url:
        raise ValueError("请至少填写作品标题、稳定作品 ID 或视频号作品页链接")
    if clean_video_id and len(clean_video_id) > 512:
        raise ValueError("稳定作品 ID 不能超过 512 个字符")
    if published_at and published_at.tzinfo:
        published_at = published_at.astimezone(timezone.utc).replace(tzinfo=None)
    clean_metrics: dict[str, int | None] = {}
    if metrics is not None and not isinstance(metrics, dict):
        raise ValueError("人工基准指标必须是对象")
    for name in ("likes", "comments", "shares", "favorites", "views"):
        raw_value = (metrics or {}).get(name)
        if raw_value in (None, ""):
            clean_metrics[name] = None
            continue
        if isinstance(raw_value, bool):
            raise ValueError(f"{name} 必须是非负整数或留空")
        try:
            value = int(raw_value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} 必须是非负整数或留空") from exc
        if value < 0 or value > 9_000_000_000_000_000_000:
            raise ValueError(f"{name} 必须是非负整数或留空")
        clean_metrics[name] = value
    row = ChannelRadarBaseline(
        target_id=target_id,
        kind=target.kind,
        source_client="wechat_client",
        platform_video_id=clean_video_id,
        canonical_url=clean_url,
        platform_account_id=(" ".join(str(platform_account_id or "").split()).strip()[:512] or None),
        account_name=(" ".join(str(account_name or "").split()).strip()[:240] or None),
        title=clean_title[:2000],
        published_at=published_at,
        metrics_json=json.dumps(clean_metrics, ensure_ascii=False),
        reviewer=" ".join(str(reviewer or "operator").split())[:120] or "operator",
        reason=" ".join(str(reason or "").split())[:500] or None,
    )
    db.add(row)
    db.flush()
    return row


def list_baselines(db: Session, *, target_id: str | None = None, limit: int = 300) -> list[dict[str, Any]]:
    query = db.query(ChannelRadarBaseline, ChannelRadarTarget.label).join(
        ChannelRadarTarget, ChannelRadarTarget.id == ChannelRadarBaseline.target_id
    )
    if target_id:
        query = query.filter(ChannelRadarBaseline.target_id == target_id)
    rows = query.order_by(ChannelRadarBaseline.observed_at.desc()).limit(max(1, min(500, limit))).all()
    return [
        {
            "id": row.id,
            "target_id": row.target_id,
            "target_label": target_label,
            "kind": row.kind,
            "source_client": row.source_client,
            "platform_video_id": row.platform_video_id,
            "canonical_url": row.canonical_url,
            "platform_account_id": row.platform_account_id,
            "account_name": row.account_name,
            "title": row.title,
            "published_at": row.published_at,
            "metrics": _json_load(row.metrics_json, {}),
            "observed_at": row.observed_at,
            "reviewer": row.reviewer,
            "reason": row.reason,
        }
        for row, target_label in rows
    ]


def cancel_pending_runs(
    db: Session,
    *,
    target_id: str | None = None,
    provider_ids: list[str] | None = None,
    all_pending: bool = False,
    reason: str = "采样任务已取消",
) -> int:
    query = db.query(ChannelRadarProbeRun).filter(ChannelRadarProbeRun.status == "pending")
    if target_id:
        query = query.filter(ChannelRadarProbeRun.target_id == target_id)
    if provider_ids is not None:
        if not provider_ids:
            return 0
        query = query.filter(ChannelRadarProbeRun.provider_id.in_(provider_ids))
    if not target_id and provider_ids is None and not all_pending:
        return 0
    count = query.update(
        {
            ChannelRadarProbeRun.status: "cancelled",
            ChannelRadarProbeRun.finished_at: datetime.utcnow(),
            ChannelRadarProbeRun.error_code: "cancelled",
            ChannelRadarProbeRun.error_message: reason[:500],
            ChannelRadarProbeRun.charge_state: "not_charged",
            ChannelRadarProbeRun.billed_amount: 0.0,
        },
        synchronize_session=False,
    )
    db.flush()
    return int(count or 0)


def evaluation_report(db: Session) -> dict[str, Any]:
    kinds: dict[str, dict[str, Any]] = {}
    for kind, title in (("account", "账号跟踪"), ("keyword", "关键词搜索")):
        target_ids = [
            row[0]
            for row in db.query(ChannelRadarTarget.id).filter(ChannelRadarTarget.kind == kind).all()
        ]
        runs = db.query(ChannelRadarProbeRun).filter(
            ChannelRadarProbeRun.target_id.in_(target_ids or [""])
        ).all()
        observations = db.query(ChannelRadarObservation).filter(
            ChannelRadarObservation.target_id.in_(target_ids or [""])
        ).all()
        baselines = db.query(ChannelRadarBaseline).filter(
            ChannelRadarBaseline.target_id.in_(target_ids or [""])
        ).all()
        obs_ids = [row.id for row in observations]
        labels = db.query(ChannelRadarLabel).filter(
            ChannelRadarLabel.observation_id.in_(obs_ids or [""])
        ).all()
        by_type: dict[str, list[ChannelRadarLabel]] = {}
        for label in labels:
            by_type.setdefault(label.label_type, []).append(label)
        relevance = by_type.get("relevance", [])
        decided_relevance = [row for row in relevance if row.label_value in {"relevant", "irrelevant"}]
        decided_identity = [
            row for row in by_type.get("account_match", [])
            if row.label_value in {"matched", "not_matched"}
        ]
        precision = (
            sum(row.label_value == "relevant" for row in decided_relevance) / len(decided_relevance)
            if decided_relevance
            else None
        )
        required_fields = ("platform_video_id", "canonical_url", "platform_account_id", "title", "published_at")
        complete = 0
        for observation in observations:
            availability = _json_load(observation.field_availability_json, {})
            if all((availability.get(field) or {}).get("state") == "available" for field in required_fields):
                complete += 1
        total_runs = len(runs)
        successful = sum(row.status == "succeeded" for row in runs)
        costs = sum(float(row.billed_amount or 0) for row in runs)
        reviewed = len(set(row.observation_id for row in labels))
        provider_reports = []
        provider_ids = sorted({run.provider_id for run in runs} | {item.provider_id for item in observations})
        for provider_id in provider_ids:
            provider_runs = [run for run in runs if run.provider_id == provider_id]
            provider_observations = [item for item in observations if item.provider_id == provider_id]
            provider_observation_ids = {item.id for item in provider_observations}
            provider_labels = [item for item in labels if item.observation_id in provider_observation_ids]
            provider_by_type: dict[str, list[ChannelRadarLabel]] = {}
            for item in provider_labels:
                provider_by_type.setdefault(item.label_type, []).append(item)
            provider_relevance = [
                item for item in provider_by_type.get("relevance", [])
                if item.label_value in {"relevant", "irrelevant"}
            ]
            provider_precision = (
                sum(item.label_value == "relevant" for item in provider_relevance) / len(provider_relevance)
                if provider_relevance else None
            )
            provider_identity = [
                item for item in provider_by_type.get("account_match", [])
                if item.label_value in {"matched", "not_matched"}
            ]
            identity_accuracy = (
                sum(item.label_value == "matched" for item in provider_identity) / len(provider_identity)
                if provider_identity else None
            )
            provider_complete = sum(
                all(
                    (_json_load(item.field_availability_json, {}).get(field) or {}).get("state") == "available"
                    for field in ("platform_video_id", "canonical_url", "platform_account_id", "title", "published_at")
                )
                for item in provider_observations
            )
            stable_ids = [item.platform_video_id for item in provider_observations if item.platform_video_id]
            stable_id_rate = len(stable_ids) / len(provider_observations) if provider_observations else None
            unique_video_count = len(set(stable_ids))
            duplicate_items = sum(
                int(_json_load(item.result_summary_json, {}).get("duplicate_count") or 0)
                for item in provider_runs
            )
            returned_items = sum(int(item.result_count or 0) for item in provider_runs)
            duplicate_rate = duplicate_items / returned_items if returned_items else (
                (len(stable_ids) - unique_video_count) / len(stable_ids) if stable_ids else None
            )
            provider_success = sum(item.status == "succeeded" for item in provider_runs)
            success_rate = provider_success / len(provider_runs) if provider_runs else None
            latencies = sorted(
                int(item.latency_ms)
                for item in provider_runs
                if item.status == "succeeded" and item.latency_ms is not None
            )
            p95_latency_ms = latencies[max(0, int(len(latencies) * 0.95 + 0.999) - 1)] if latencies else None
            reviewed_label_count = len(provider_relevance) if kind == "keyword" else len(provider_identity)
            quality = provider_precision if kind == "keyword" else identity_accuracy
            thresholds_pass = (
                quality is not None
                and quality >= (0.70 if kind == "keyword" else 0.98)
                and (provider_complete / len(provider_observations) if provider_observations else 0) >= 0.95
                and success_rate is not None and success_rate >= 0.95
                and (stable_id_rate is None or stable_id_rate >= 0.80)
            )
            sample_sufficient = reviewed_label_count >= (100 if kind == "keyword" else 30)
            provider_baselines = [item for item in baselines]
            matchable_baselines = [
                item for item in provider_baselines if item.platform_video_id or item.canonical_url
            ]
            observed_keys_by_target: dict[str, set[str]] = {}
            for item in provider_observations:
                if item.platform_video_id:
                    observed_keys_by_target.setdefault(item.target_id or "", set()).add(
                        "id:" + item.platform_video_id
                    )
                if item.canonical_url:
                    observed_keys_by_target.setdefault(item.target_id or "", set()).add(
                        "url:" + item.canonical_url
                    )
            matched_baseline_ids = 0
            for baseline in matchable_baselines:
                keys = set()
                if baseline.platform_video_id:
                    keys.add("id:" + baseline.platform_video_id)
                if baseline.canonical_url:
                    keys.add("url:" + baseline.canonical_url)
                if keys.intersection(observed_keys_by_target.get(baseline.target_id, set())):
                    matched_baseline_ids += 1
            baseline_coverage = (
                matched_baseline_ids / len(matchable_baselines) if matchable_baselines else None
            )
            if not sample_sufficient:
                recommendation = "insufficient_data"
            elif not thresholds_pass:
                recommendation = "no_go"
            elif kind == "account" and (
                baseline_coverage is None or baseline_coverage < 0.90
            ):
                recommendation = "conditional"
            else:
                recommendation = "go"
            provider_reports.append(
                {
                    "provider_id": provider_id,
                    "run_count": len(provider_runs),
                    "success_rate": success_rate,
                    "observation_count": len(provider_observations),
                    "reviewed_count": len(provider_observation_ids & {item.observation_id for item in provider_labels}),
                    "label_decision_count": reviewed_label_count,
                    "relevance_precision": provider_precision,
                    "account_identity_accuracy": identity_accuracy,
                    "field_completeness": provider_complete / len(provider_observations) if provider_observations else None,
                    "stable_id_rate": stable_id_rate,
                    "baseline_count": len(provider_baselines),
                    "baseline_matchable_count": len(matchable_baselines),
                    "baseline_coverage_rate": baseline_coverage,
                    "duplicate_rate": duplicate_rate,
                    "latency_p95_ms": p95_latency_ms,
                    "cost_usd": round(sum(float(item.billed_amount or 0) for item in provider_runs), 4),
                    "sample_sufficient": sample_sufficient,
                    "recommendation": recommendation,
                    "recommendation_note": (
                        "账号作品覆盖率还需录入足量且含稳定 ID 或作品页的人工客户端基准"
                        if kind == "account" and (baseline_coverage is None or baseline_coverage < 0.90)
                        else "按人工标签和当前试点门槛计算"
                    ),
                }
            )
        decision_count = len(decided_relevance) if kind == "keyword" else len(decided_identity)
        kinds[kind] = {
            "kind": kind,
            "title": title,
            "target_count": len(target_ids),
            "run_count": total_runs,
            "success_rate": successful / total_runs if total_runs else None,
            "observation_count": len(observations),
            "baseline_count": len(baselines),
            "baseline_matchable_count": sum(bool(row.platform_video_id or row.canonical_url) for row in baselines),
            "reviewed_count": reviewed,
            "relevance_precision": precision,
            "field_completeness": complete / len(observations) if observations else None,
            "cost_usd": round(costs, 4),
            "decision_count": decision_count,
            "sample_sufficient": decision_count >= (100 if kind == "keyword" else 30),
            "recommendation": "insufficient_data" if decision_count < (100 if kind == "keyword" else 30) else "review_required",
            "providers": provider_reports,
        }
    return {"generated_at": datetime.utcnow(), "segments": kinds}


def provider_status(db: Session) -> list[dict[str, Any]]:
    statuses = []
    for provider in provider_catalog():
        last_success = (
            db.query(ChannelRadarProbeRun)
            .filter(
                ChannelRadarProbeRun.provider_id == provider["id"],
                ChannelRadarProbeRun.status == "succeeded",
            )
            .order_by(ChannelRadarProbeRun.finished_at.desc())
            .first()
        )
        today = provider_usage(db, provider["id"])
        provider["last_success_at"] = last_success.finished_at if last_success else None
        provider["today_calls"] = today["calls_used"]
        provider["today_spend_reserved_usd"] = today["spend_reserved_usd"]
        statuses.append(provider)
    return statuses


def purge_expired(db: Session) -> int:
    retention_days = max(1, min(365, int(load_config().get("retention_days") or 30)))
    cutoff = datetime.utcnow() - timedelta(days=retention_days)
    expired_run_ids = [
        row[0]
        for row in db.query(ChannelRadarProbeRun.id)
        .filter(ChannelRadarProbeRun.created_at < cutoff)
        .all()
    ]
    if not expired_run_ids:
        return 0
    observation_ids = [
        row[0]
        for row in db.query(ChannelRadarObservation.id)
        .filter(ChannelRadarObservation.probe_run_id.in_(expired_run_ids))
        .all()
    ]
    if observation_ids:
        db.query(ChannelRadarLabel).filter(ChannelRadarLabel.observation_id.in_(observation_ids)).delete(
            synchronize_session=False
        )
        db.query(ChannelRadarObservation).filter(
            ChannelRadarObservation.id.in_(observation_ids)
        ).delete(synchronize_session=False)
    deleted = db.query(ChannelRadarProbeRun).filter(
        ChannelRadarProbeRun.id.in_(expired_run_ids)
    ).delete(synchronize_session=False)
    db.commit()
    return int(deleted or 0)
