"""Watermark check when an image becomes selectable, and removal for one image."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

INDEX_FIELDS = ("id", "article_id", "score", "description", "watermark")


def inspect_path(raw: str) -> dict:
    """OpenCV check. Missing or unreadable files stay unchecked."""
    path = _existing_file(raw)
    if path is None:
        return {"watermark": None, "watermark_checked": False}
    try:
        from services.image_watermark_detect import detect_watermark_regions

        regions = detect_watermark_regions(path)
    except Exception:
        return {"watermark": None, "watermark_checked": False}
    return {"watermark": bool(regions), "watermark_checked": True}


def annotate_pack(session: Session, pack: dict) -> bool:
    """Detect watermarks on selectable images that have not been checked yet."""
    from src.db.models.ingestion import ArticleImage

    changed = False
    for row in pack.get("images") or []:
        if not isinstance(row, dict) or row.get("watermark_checked"):
            continue
        image_id = str(row.get("id") or "")
        image = session.get(ArticleImage, image_id) if image_id else None
        path = str(getattr(image, "local_path", "") or "")
        row.update(inspect_path(path))
        changed = True
    return changed


def remove_watermark(session: Session, pack: dict, image_id: str) -> str:
    """Inpaint the regions found on one selectable image. The original file stays."""
    image_id = (image_id or "").strip()
    row = next(
        (
            item
            for item in pack.get("images") or []
            if isinstance(item, dict) and str(item.get("id") or "") == image_id
        ),
        None,
    )
    if row is None:
        raise ValueError("素材包里没有这张图")
    from src.db.models.ingestion import ArticleImage

    image = session.get(ArticleImage, image_id)
    path = _existing_file(str(getattr(image, "local_path", "") or ""))
    if path is None:
        row["watermark_checked"] = False
        row["watermark"] = None
        raise ValueError("这张图没有本地文件")
    from services.image_watermark_detect import detect_watermark_regions

    try:
        regions = detect_watermark_regions(path)
    except Exception as exc:
        row["watermark_checked"] = False
        row["watermark"] = None
        raise ValueError(f"水印检测没有完成：{exc}") from exc
    row["watermark_checked"] = True
    row["watermark"] = bool(regions)
    if not regions:
        row["clean"] = {"status": "skipped", "reason": "no_regions", "cleaned_path": ""}
        return "这张图没有检出水印，不用去"
    from services.watermark_inpaint import inpaint_regions

    try:
        output = inpaint_regions(
            path,
            regions,
            output_stem_suffix="_agent_clean",
            allow_mock=False,
        )
    except RuntimeError as exc:
        reason = "lama_unavailable" if "lama_unavailable" in str(exc) else "inpaint_error"
        row["clean"] = {"status": "failed", "reason": reason, "cleaned_path": ""}
        if reason == "lama_unavailable":
            return "去水印组件还没装好，这张图先不要用"
        return f"去水印没有完成：{exc}"
    row["clean"] = {"status": "cleaned", "reason": "ok", "cleaned_path": str(output)}
    row["watermark"] = False
    return f"已去掉水印：{image_id}"


def _existing_file(raw: str) -> Path | None:
    from src.utils.paths import resolve_local_asset_path

    text = str(raw or "").strip()
    if not text:
        return None
    direct = Path(text)
    if direct.is_file():
        return direct
    return resolve_local_asset_path(text)
