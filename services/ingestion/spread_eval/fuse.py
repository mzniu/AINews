"""Fuse geometry + VL meaning into spread-eval-v1."""
from __future__ import annotations

from typing import Any

from services.ingestion.spread_eval.composition import composition_payload
from services.ingestion.spread_eval.frames import (
    edge_risk_if_zoom,
    letterbox_into_card,
    project_box,
    project_point,
    safe_zone_score,
    scale_score,
    subject_in_risk_zone,
)
from services.ingestion.spread_eval.types import (
    ASPECTS,
    BLOCKED_ROLES,
    DEFAULT_EDITORIAL_WEIGHTS,
    DEFAULT_SPREAD_WEIGHTS,
    READABILITY_DIMS,
    SCHEMA,
    Box,
    FrameEval,
    GeometryDigest,
    level_to_score,
    score_to_level,
)


def _cfg_weights(cfg: dict[str, Any] | None, key: str, defaults: dict[str, float]) -> dict[str, float]:
    block = (cfg or {}).get(key) or {}
    out = dict(defaults)
    for name in defaults:
        if name in block:
            out[name] = float(block[name])
    total = sum(out.values()) or 1.0
    return {name: value / total for name, value in out.items()}


def _level_dim(score: float, why: str, *, cap: str | None = None) -> dict[str, Any]:
    level = score_to_level(score)
    if cap == "ok" and level == "clear":
        level = "ok"
        score = min(score, 69.0)
    return {"score": int(round(max(0.0, min(100.0, score)))), "level": level, "why": why[:80]}


def _vl_dim(vl_aspect: dict[str, Any] | None, name: str) -> tuple[str | None, str]:
    if not vl_aspect:
        return None, ""
    item = vl_aspect.get(name) or {}
    level = item.get("level")
    why = str(item.get("why") or "")
    if level not in {"clear", "ok", "weak"}:
        return None, why
    return str(level), why


def _spread_total(levels: dict[str, dict[str, Any]], cfg: dict[str, Any] | None) -> int:
    weights = _cfg_weights(cfg, "spread_weights", DEFAULT_SPREAD_WEIGHTS)
    total = 0.0
    for name in READABILITY_DIMS:
        total += float((levels.get(name) or {}).get("score") or 0) * weights[name]
    return int(round(max(0.0, min(100.0, total))))


def _verdict_and_hint(
    levels: dict[str, dict[str, Any]],
    *,
    in_risk: bool,
    dual_peak: bool,
) -> tuple[str, str, str]:
    weak = [name for name, item in levels.items() if item.get("level") == "weak"]
    hard = [name for name in weak if name in {"focus", "scale", "contrast"}]
    if len(weak) >= 2 and hard:
        return "weak_for_spread", "none", "结构问题不在框，裁切救不了。"
    if in_risk:
        return "fixable", "shift_from_safe_zone", "关键信息落在安全区外，改框或改 letterbox 锚点可救。"
    if (levels.get("scale") or {}).get("level") == "weak":
        return "fixable", "tighten_on_subject", "主体占比偏小，收紧取景能提高缩略可读。"
    if dual_peak:
        return "fixable", "reduce_competing_mass", "画面上有第二处高能量，需要削弱抢戏物。"
    why_bits = [str((levels.get(name) or {}).get("why") or "") for name in READABILITY_DIMS]
    why = next((item for item in why_bits if item), "作为该画幅的讯息，结构清楚。")
    return "readable", "none", why


def score_spread_frame(
    geom: GeometryDigest,
    aspect: str,
    slot: str,
    vl_aspect: dict[str, Any] | None,
    cfg: dict[str, Any] | None = None,
) -> FrameEval:
    mode = "letterbox" if slot == "chronicle" else "center_crop"
    src_box = geom.primary_box or Box(0.25, 0.25, 0.5, 0.5, score=0.2)
    if slot == "chronicle" and aspect == "9:16":
        framed = letterbox_into_card(src_box, src_w=geom.width or 1, src_h=geom.height or 1)
        center = (framed.cx, framed.cy)
    else:
        framed = project_box(src_box, src_w=geom.width or 1, src_h=geom.height or 1, aspect=aspect, mode=mode)
        center = project_point(
            geom.visual_center,
            src_w=geom.width or 1,
            src_h=geom.height or 1,
            aspect=aspect,
            mode=mode,
        )

    in_risk = subject_in_risk_zone(framed, aspect, slot)
    scale = scale_score(framed, geom.thumb_visibility)
    safe = safe_zone_score(in_risk, geom.primary_box)
    contrast = float(geom.contrast_score)

    vl_focus, focus_why = _vl_dim(vl_aspect, "focus")
    vl_contrast, contrast_why = _vl_dim(vl_aspect, "contrast")
    vl_narr, narr_why = _vl_dim(vl_aspect, "narrative")
    vl_dens, dens_why = _vl_dim(vl_aspect, "density")
    _, scale_why = _vl_dim(vl_aspect, "scale")
    _, safe_why = _vl_dim(vl_aspect, "safe_zone")

    meaning_missing = vl_aspect is None
    if vl_contrast:
        contrast = min(contrast, float(level_to_score(vl_contrast)))

    focus_score = float(level_to_score(vl_focus)) if vl_focus else (50.0 if meaning_missing else 55.0)
    focus_cap = "ok" if geom.dual_peak else None
    if geom.dual_peak:
        extra = "画面上有第二处高能量"
        focus_why = f"{focus_why}；{extra}".strip("；") if focus_why else extra

    if not scale_why:
        scale_why = "几何：主体在该画幅下的占比与缩略可见度。"
    if not safe_why:
        safe_why = "几何：关键区域落在安全区外。" if in_risk else "几何：主体落在安全区内。"
    if score_to_level(scale) == "weak" or score_to_level(safe) == "weak":
        # geometry lock: VL cannot upgrade these
        pass

    if meaning_missing:
        narr_score, narr_why = 50.0, narr_why or "意义层暂缺"
        dens_score, dens_why = 50.0, dens_why or "意义层暂缺"
        if not vl_focus:
            focus_why = focus_why or "意义层暂缺"
    else:
        narr_score = float(level_to_score(vl_narr)) if vl_narr else 55.0
        dens_score = float(level_to_score(vl_dens)) if vl_dens else 55.0
        narr_why = narr_why or "模型判断叙事完整度。"
        dens_why = dens_why or "模型判断信息密度。"

    if not contrast_why:
        contrast_why = "缩略尺寸下主体与背景的明度差。"

    levels = {
        "focus": _level_dim(focus_score, focus_why or "焦点是否唯一。", cap=focus_cap),
        "scale": _level_dim(scale, scale_why),
        "safe_zone": _level_dim(safe, safe_why),
        "contrast": _level_dim(contrast, contrast_why),
        "narrative": _level_dim(narr_score, narr_why),
        "density": _level_dim(dens_score, dens_why),
    }
    if score_to_level(safe) == "weak" and levels["safe_zone"]["level"] == "clear":
        levels["safe_zone"]["level"] = "weak"
    if score_to_level(scale) == "weak" and levels["scale"]["level"] == "clear":
        levels["scale"]["level"] = "weak"

    verdict, fix_hint, why = _verdict_and_hint(levels, in_risk=in_risk, dual_peak=geom.dual_peak)
    spread = _spread_total(levels, cfg)
    return FrameEval(
        aspect=aspect,
        slot=slot,
        verdict=verdict,
        spread_score=spread,
        levels=levels,
        why=why,
        fix_hint=fix_hint,
        composition=composition_payload(center, aspect),
        edge_risk_if_zoom=edge_risk_if_zoom(geom.edge_energy) if slot == "chronicle" else False,
    )


def editorial_total(vl_payload: dict[str, Any], cfg: dict[str, Any] | None = None) -> tuple[float, str]:
    editorial = _editorial_from_payload(vl_payload)
    weights = _cfg_weights(cfg, "editorial_weights", DEFAULT_EDITORIAL_WEIGHTS)
    weighted = 0.0
    for key, weight in weights.items():
        score = float((editorial.get(key) or {}).get("score") or 0)
        weighted += score * weight * 10.0

    penalties = list(vl_payload.get("penalties") or [])
    penalty_cfg = (cfg or {}).get("penalties") or {}
    deducted = 0.0
    for item in penalties:
        reason = str(item.get("reason") or "")
        points = item.get("points")
        if points is None and reason in penalty_cfg:
            points = penalty_cfg[reason]
        deducted += float(points or 0)

    role = str(editorial.get("image_role") or "other")
    if role in BLOCKED_ROLES:
        deducted += float(penalty_cfg.get(role, 20))

    named = str(editorial.get("named_figure") or "n/a")
    if named not in {"", "n/a", "None"}:
        total_bonus = float((cfg or {}).get("named_figure_bonus") or 0)
        weighted += total_bonus

    total = max(0.0, min(100.0, round(weighted - deducted, 1)))
    grades = (cfg or {}).get("grades") or {}
    if total >= float(grades.get("A", 80)):
        grade = "A"
    elif total >= float(grades.get("B", 60)):
        grade = "B"
    elif total >= float(grades.get("C", 40)):
        grade = "C"
    else:
        grade = "D"
    if vl_payload.get("reject") or role in BLOCKED_ROLES:
        forced = float(((cfg or {}).get("prefilter") or {}).get("forced_d_score", 20))
        return forced, "D"
    return total, grade


def _as_scored_dim(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        raw = value.get("score")
        try:
            score = float(raw) if raw is not None else 0.0
        except (TypeError, ValueError):
            score = 0.0
        signals = value.get("signals") if isinstance(value.get("signals"), list) else []
        return {**value, "score": score, "signals": signals}
    if isinstance(value, (int, float)):
        return {"score": float(value), "signals": []}
    return {"score": 0.0, "signals": []}


def _editorial_from_payload(vl_payload: dict[str, Any]) -> dict[str, Any]:
    editorial = dict(vl_payload.get("editorial") or {})
    dims = vl_payload.get("dimensions") or {}
    if "info_value" not in editorial and "information_value" in editorial:
        editorial["info_value"] = editorial.get("information_value")
    for src, dest in (
        ("topic_relevance", "topic_relevance"),
        ("info_value", "info_value"),
        ("information_value", "info_value"),
        ("compliance", "compliance"),
    ):
        if dest not in editorial and src in dims:
            editorial[dest] = dims[src]
    for key in ("topic_relevance", "info_value", "compliance"):
        if key in editorial:
            editorial[key] = _as_scored_dim(editorial.get(key))
    if "image_role" not in editorial:
        penalties = {str(item.get("reason") or "") for item in (vl_payload.get("penalties") or [])}
        if "chapter_title" in penalties:
            editorial["image_role"] = "chapter_title"
        elif "transition_decor" in penalties:
            editorial["image_role"] = "transition_decor"
        elif "logo_only" in penalties:
            editorial["image_role"] = "logo"
        else:
            editorial["image_role"] = "hero"
    editorial.setdefault("named_figure", "n/a")
    return editorial


def _legacy_aspect_from_dims(dims: dict[str, Any]) -> dict[str, Any] | None:
    flash = dims.get("flash_fit") or {}
    score = flash.get("score")
    if score is None:
        return None
    level = "clear" if float(score) >= 7 else "ok" if float(score) >= 4 else "weak"
    why = "、".join(str(s) for s in (flash.get("signals") or [])[:2])
    return {
        name: {"level": level, "why": why or "由旧主画面分映射"}
        for name in READABILITY_DIMS
    }


def fuse_artifact(
    geom: GeometryDigest,
    vl_payload: dict[str, Any],
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    editorial = _editorial_from_payload(vl_payload)
    per_aspect = dict(vl_payload.get("per_aspect") or {})
    if not per_aspect:
        mapped = _legacy_aspect_from_dims(vl_payload.get("dimensions") or {})
        if mapped:
            per_aspect = {aspect: mapped for aspect in ASPECTS}

    meaning_missing = not per_aspect and not vl_payload.get("intended_message")
    frames: dict[str, dict[str, Any]] = {}
    for aspect in ASPECTS:
        vl_aspect = per_aspect.get(aspect)
        social = score_spread_frame(geom, aspect, "social", vl_aspect, cfg)
        frames[aspect] = {"social": social.to_dict()}
        if aspect == "9:16":
            chronicle = score_spread_frame(geom, aspect, "chronicle", vl_aspect, cfg)
            frames[aspect]["chronicle"] = chronicle.to_dict()

    edit_total, edit_grade = editorial_total(vl_payload, cfg)
    primary = primary_spread({"frames": frames}, cfg)
    return {
        "schema": SCHEMA,
        "intended_message": vl_payload.get("intended_message") or "",
        "primary_subject": vl_payload.get("primary_subject") or "",
        "competing_subjects": list(vl_payload.get("competing_subjects") or []),
        "composition_note": vl_payload.get("composition_note") or "",
        "editorial": editorial,
        "editorial_total": edit_total,
        "editorial_grade": edit_grade,
        "geometry": geom.to_dict(),
        "frames": frames,
        "spread_score": primary.spread_score if primary else 0,
        "frame_verdict": primary.verdict if primary else "weak_for_spread",
        "meaning_missing": meaning_missing,
        "caption": vl_payload.get("caption"),
        "content_description": vl_payload.get("content_description") or vl_payload.get("caption"),
        "verdict": vl_payload.get("verdict") or (primary.why if primary else ""),
    }


def primary_spread(artifact: dict[str, Any], cfg: dict[str, Any] | None = None) -> FrameEval:
    primary = (cfg or {}).get("primary_frame") or {}
    aspect = str(primary.get("aspect") or "9:16")
    slot = str(primary.get("slot") or "chronicle")
    frame = ((artifact.get("frames") or {}).get(aspect) or {}).get(slot)
    if not frame:
        frame = ((artifact.get("frames") or {}).get("9:16") or {}).get("chronicle") or {}
    return FrameEval(
        aspect=str(frame.get("aspect") or aspect),
        slot=str(frame.get("slot") or slot),
        verdict=str(frame.get("verdict") or "weak_for_spread"),
        spread_score=int(frame.get("spread_score") or 0),
        levels=dict(frame.get("levels") or {}),
        why=str(frame.get("why") or ""),
        fix_hint=str(frame.get("fix_hint") or "none"),
        composition=dict(frame.get("composition") or {}),
        edge_risk_if_zoom=bool(frame.get("edge_risk_if_zoom")),
    )
