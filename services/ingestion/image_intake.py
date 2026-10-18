"""Post-download image intake screening (dimensions, size, URL hints)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from services.ingestion.image_scorer import load_image_scoring_config
from src.utils.paths import resolve_local_asset_path


@dataclass(frozen=True)
class IntakeScreenResult:
    passed: bool
    hard_reject: bool
    reason: str | None = None
    detail: str | None = None


def load_image_intake_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = config or load_image_scoring_config()
    intake = cfg.get("intake") or {}
    prefilter = cfg.get("prefilter") or {}
    return {
        "enabled": bool(intake.get("enabled", True)),
        "min_short_edge": int(intake.get("min_short_edge", 360)),
        "min_width": int(intake.get("min_width", 320)),
        "min_height": int(intake.get("min_height", 240)),
        "min_file_bytes": int(intake.get("min_file_bytes", 10240)),
        "max_aspect_ratio": float(intake.get("max_aspect_ratio", 5.0)),
        "min_aspect_ratio": float(intake.get("min_aspect_ratio", 0.25)),
        "bad_url_hints": list(intake.get("bad_url_hints") or prefilter.get("bad_url_hints") or []),
        "url_hint_hard_reject": bool(intake.get("url_hint_hard_reject", True)),
        "on_hard_reject_delete_file": bool(intake.get("on_hard_reject_delete_file", True)),
        "qrcode_detect": bool(intake.get("qrcode_detect", True)),
        "dedupe_enabled": bool(intake.get("dedupe_enabled", True)),
        "dhash_max_distance": int(intake.get("dhash_max_distance", 6)),
    }


def probe_local_image(path: Path | None) -> tuple[int, int, int]:
    """Return (width, height, byte_size). Zero dimensions if unreadable."""
    if path is None or not path.is_file():
        return 0, 0, 0
    try:
        byte_size = path.stat().st_size
    except OSError:
        byte_size = 0
    if byte_size <= 0:
        return 0, 0, 0
    try:
        from PIL import Image

        with Image.open(path) as img:
            width, height = img.size
            return int(width), int(height), int(byte_size)
    except Exception:
        return 0, 0, int(byte_size)


def screen_image_intake(
    *,
    original_url: str,
    local_path: str | None,
    width: int | None,
    height: int | None,
    byte_size: int | None,
    download_status: str = "ok",
    config: dict[str, Any] | None = None,
) -> IntakeScreenResult:
    """Evaluate intake rules. hard_reject=True means delete file + mark rejected when applied."""
    rules = load_image_intake_config(config)
    if not rules.get("enabled", True):
        return IntakeScreenResult(passed=True, hard_reject=False)

    if download_status != "ok":
        return IntakeScreenResult(
            passed=False,
            hard_reject=False,
            reason="download_not_ok",
            detail=download_status,
        )

    path = resolve_local_asset_path(local_path) if local_path else None
    w = int(width or 0)
    h = int(height or 0)
    nbytes = int(byte_size or 0)
    if path is not None and path.is_file() and (w <= 0 or h <= 0 or nbytes <= 0):
        w, h, nbytes = probe_local_image(path)

    if path is None or not path.is_file():
        return IntakeScreenResult(
            passed=False,
            hard_reject=True,
            reason="file_missing",
            detail=local_path,
        )

    if w <= 0 or h <= 0:
        return IntakeScreenResult(
            passed=False,
            hard_reject=True,
            reason="not_decodable",
            detail=local_path,
        )

    if nbytes > 0 and nbytes < int(rules["min_file_bytes"]):
        return IntakeScreenResult(
            passed=False,
            hard_reject=True,
            reason="file_too_small",
            detail=f"{nbytes}B",
        )

    short_edge = min(w, h)
    if short_edge < int(rules["min_short_edge"]):
        return IntakeScreenResult(
            passed=False,
            hard_reject=True,
            reason="short_edge_below_min",
            detail=f"{w}x{h}",
        )

    if w < int(rules["min_width"]) or h < int(rules["min_height"]):
        return IntakeScreenResult(
            passed=False,
            hard_reject=True,
            reason="dimensions_below_min",
            detail=f"{w}x{h}",
        )

    ratio = w / max(h, 1)
    if ratio < float(rules["min_aspect_ratio"]) or ratio > float(rules["max_aspect_ratio"]):
        return IntakeScreenResult(
            passed=False,
            hard_reject=True,
            reason="extreme_aspect",
            detail=f"{w}x{h} ratio={ratio:.2f}",
        )

    url_lower = (original_url or "").lower()
    path_lower = str(path).lower()
    for hint in rules.get("bad_url_hints") or []:
        token = str(hint).lower()
        if not token:
            continue
        if token in url_lower or token in path_lower:
            hard = bool(rules.get("url_hint_hard_reject", True))
            return IntakeScreenResult(
                passed=False,
                hard_reject=hard,
                reason="bad_url_hint",
                detail=token,
            )

    if rules.get("qrcode_detect", True):
        from services.ingestion.image_qrcode_detect import image_contains_qrcode

        if image_contains_qrcode(path):
            return IntakeScreenResult(
                passed=False,
                hard_reject=False,
                reason="qrcode",
                detail="opencv",
            )

    return IntakeScreenResult(passed=True, hard_reject=False)


def apply_hard_reject_file_delete(local_path: str | None, result: IntakeScreenResult) -> None:
    if not result.hard_reject:
        return
    rules = load_image_intake_config()
    if not rules.get("on_hard_reject_delete_file", True):
        return
    path = resolve_local_asset_path(local_path)
    if path is not None and path.is_file():
        try:
            path.unlink()
        except OSError:
            pass


def process_post_download_intake(
    *,
    original_url: str,
    download_status: str,
    local_path: str | None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run intake after a successful download; returns fields for ArticleImage / image dict."""
    if download_status != "ok" or not local_path:
        return {}

    cfg = config or load_image_scoring_config()
    path = resolve_local_asset_path(local_path)
    w, h, nbytes = probe_local_image(path)
    result = screen_image_intake(
        original_url=original_url,
        local_path=local_path,
        width=w if w > 0 else None,
        height=h if h > 0 else None,
        byte_size=nbytes if nbytes > 0 else None,
        download_status="ok",
        config=cfg,
    )
    fields: dict[str, Any] = {
        "width": w if w > 0 else None,
        "height": h if h > 0 else None,
        "byte_size": nbytes if nbytes > 0 else None,
    }
    if result.passed:
        fields["screen_status"] = "passed"
        fields["screen_reason"] = None
        return fields

    reason = (result.reason or "unknown")[:64]
    fields["screen_reason"] = reason
    if result.reason == "qrcode":
        fields["screen_status"] = "unavailable"
        fields["download_status"] = "rejected"
        fields["local_path"] = local_path
        return fields

    if result.hard_reject:
        apply_hard_reject_file_delete(local_path, result)
        fields["screen_status"] = "rejected"
        fields["download_status"] = "rejected"
        fields["local_path"] = None
        return fields

    fields["screen_status"] = "soft"
    return fields


def apply_intake_to_article_image_row(
    row: Any,
    *,
    config: dict[str, Any] | None = None,
) -> IntakeScreenResult | None:
    """Update an ArticleImage ORM row in place; delete file and evals on hard reject."""
    cfg = config or load_image_scoring_config()
    if row.download_status != "ok":
        return None

    path = resolve_local_asset_path(row.local_path) if row.local_path else None
    w, h, nbytes = probe_local_image(path)
    if w > 0:
        row.width = w
    if h > 0:
        row.height = h
    if nbytes > 0:
        row.byte_size = nbytes

    result = screen_image_intake(
        original_url=row.original_url,
        local_path=row.local_path,
        width=row.width,
        height=row.height,
        byte_size=row.byte_size,
        download_status=row.download_status,
        config=cfg,
    )
    if result.passed:
        row.screen_status = "passed"
        row.screen_reason = None
        return result

    row.screen_reason = (result.reason or "unknown")[:64]
    if result.reason == "qrcode":
        row.screen_status = "unavailable"
        row.download_status = "rejected"
        return result

    if result.hard_reject:
        from sqlalchemy.orm import object_session

        from services.ingestion.image_content_dedupe import resolved_path_shared

        session = object_session(row)
        shared = session is not None and resolved_path_shared(
            session, row.local_path, exclude_id=row.id
        )
        if not shared:
            apply_hard_reject_file_delete(row.local_path, result)
        row.screen_status = "rejected"
        row.download_status = "rejected"
        row.local_path = None
        return result

    row.screen_status = "soft"
    return result
