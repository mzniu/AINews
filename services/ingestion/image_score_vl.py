"""Vision-model batch scoring for article images."""
from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from loguru import logger

from services.ingestion.image_scorer import load_image_scoring_config
from services.model_config.registry import get_vision_client

_JSON_BLOCK_RE = re.compile(r"\{[\s\S]*\}")
_JSON_ARRAY_RE = re.compile(r"\[[\s\S]*\]")
_JSON_FENCE_RE = re.compile(r"^```(?:json)?\s*([\s\S]*?)\s*```$", re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def _strip_code_fence(text: str) -> str:
    stripped = text.strip()
    match = _JSON_FENCE_RE.match(stripped)
    if match:
        return match.group(1).strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()


def _fix_trailing_commas(text: str) -> str:
    previous = None
    current = text
    while previous != current:
        previous = current
        current = _TRAILING_COMMA_RE.sub(r"\1", current)
    return current


def _close_truncated_json(text: str) -> str | None:
    """Best-effort close of a truncated JSON object/array so editorial can still parse."""
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    in_str = False
    escape = False
    stack: list[str] = []
    for char in stripped:
        if in_str:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
            continue
        if char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if not stack or stack[-1] != char:
                return None
            stack.pop()
    if in_str:
        stripped += '"'
    cut = stripped.rstrip()
    if cut.endswith(","):
        cut = cut[:-1]
    if not stack:
        return cut
    return cut + "".join(reversed(stack))


def _as_json_dict(data: Any) -> dict[str, Any] | None:
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        return {"images": [item for item in data if isinstance(item, dict)]}
    return None


def _load_json_payload(text: str) -> dict[str, Any] | None:
    cleaned = _strip_code_fence(text)
    if not cleaned:
        return None

    candidates = [cleaned]
    obj_match = _JSON_BLOCK_RE.search(cleaned)
    if obj_match:
        candidates.append(obj_match.group(0))
    arr_match = _JSON_ARRAY_RE.search(cleaned)
    if arr_match:
        candidates.append(arr_match.group(0))
    repaired = _close_truncated_json(cleaned)
    if repaired:
        candidates.append(repaired)

    for candidate in candidates:
        variants = [candidate, _fix_trailing_commas(candidate)]
        for variant in variants:
            try:
                data = json.loads(variant)
            except json.JSONDecodeError:
                continue
            parsed = _as_json_dict(data)
            if parsed is not None:
                return parsed
    return None


def _resolve_max_tokens(
    profile: dict[str, Any],
    *,
    image_count: int,
    vl_cfg: dict[str, Any],
) -> int:
    per_image = int(vl_cfg.get("max_tokens_per_image", 700))
    floor = int(vl_cfg.get("min_max_tokens", 2048))
    ceiling = int(vl_cfg.get("max_max_tokens", 8192))
    profile_default = int(profile.get("max_tokens") or floor)
    needed = per_image * max(1, image_count) + 256
    return min(ceiling, max(floor, profile_default, needed))


def _build_prompt(
    *,
    article_title: str,
    article_summary: str | None,
    keywords: list[str],
    content_excerpt: str | None,
    image_ids: list[str],
    geometry_by_id: dict[str, dict] | None = None,
) -> str:
    kw = "、".join(keywords[:8]) if keywords else "无"
    ids = ", ".join(image_ids)
    geom_lines = []
    for sid in image_ids:
        digest = (geometry_by_id or {}).get(sid) or {}
        geom_lines.append(
            f"- {sid}: primary_box={digest.get('primary_box')}, "
            f"visual_center={digest.get('visual_center')}, "
            f"palette={digest.get('palette')}, dual_peak={digest.get('dual_peak')}"
        )
    geom_block = "\n".join(geom_lines) if geom_lines else "无"
    return f"""你是 AI 快讯短视频的配图编辑。目标成片为 **8–12 秒 9:16 Chronicle 画布**，通常只选 **3–4 张主画面**。
评估分两层：选题（这张图能不能讲这篇稿）+ 意义层（四个画幅好不好读）。
不要输出像素框。不要写「容易爆」「传播分」。构图术语必须点名画幅和画面零件。

【文章】
标题：{article_title}
摘要：{article_summary or "无"}
关键词：{kw}
正文节选：{content_excerpt or "无"}

【待评图片 ID】
{ids}

【几何摘要（机器已测，坐标 0-1，勿改框）】
{geom_block}

【画幅安全区】
- 1:1 四边 6%
- 4:5 上沿 8%
- 9:16 社媒：上 11% / 下 20%；成片 Chronicle 另有标题带与摘要带
- 16:9 左右 8%，中央 50% 必须保住

选题层 0-10：topic_relevance / info_value / compliance。
image_role 只能是 hero|evidence|chapter_title|transition_decor|logo|other。
named_figure：仅当标题/摘要出现可指认人物且图中清晰出镜时写人名，否则 n/a。

per_aspect 四个画幅各六项，level 只能是 clear|ok|weak，why ≤40 字：
focus, scale, safe_zone, contrast, narrative, density。
composition_note ≤40 字，必须落到这个框（切手、字幕带、交叉点），禁止空讲黄金分割。

**强烈不推荐** penalties.reason：chapter_title / transition_decor / logo_only / ad_banner / off_topic。
reject=true 表示强烈不建议使用。

只输出一个 JSON 对象：
{{
  "images": [
    {{
      "source_id": "图片ID",
      "editorial": {{
        "topic_relevance": {{"score": 8, "signals": ["信号"]}},
        "info_value": {{"score": 7, "signals": []}},
        "compliance": {{"score": 9, "signals": []}},
        "image_role": "hero",
        "named_figure": "n/a"
      }},
      "intended_message": "一句话：这张图在说什么",
      "primary_subject": "主体",
      "competing_subjects": [],
      "gaze_or_gesture": "",
      "color_attention": "",
      "composition_note": "",
      "per_aspect": {{
        "1:1": {{
          "focus": {{"level": "clear", "why": ""}},
          "scale": {{"level": "ok", "why": ""}},
          "safe_zone": {{"level": "clear", "why": ""}},
          "contrast": {{"level": "clear", "why": ""}},
          "narrative": {{"level": "ok", "why": ""}},
          "density": {{"level": "ok", "why": ""}}
        }},
        "4:5": {{}},
        "9:16": {{}},
        "16:9": {{}}
      }},
      "penalties": [],
      "caption": "一句话配图标题",
      "content_description": "客观描述画面主体、场景、关键文字，用于去重",
      "verdict": "是否适合进 3–4 张主画面",
      "reject": false
    }}
  ]
}}"""


def _encode_image_data_url(path: Path, *, max_edge_px: int = 1280) -> str:
    from PIL import Image

    with Image.open(path) as img:
        img = img.convert("RGB")
        w, h = img.size
        longest = max(w, h)
        if longest > max_edge_px:
            scale = max_edge_px / longest
            img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _looks_like_vl_item(data: dict[str, Any]) -> bool:
    return any(
        key in data
        for key in ("source_id", "editorial", "dimensions", "per_aspect", "intended_message")
    )


def _coerce_scored_dim(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        raw_score = value.get("score")
        try:
            score = float(raw_score) if raw_score is not None else 0.0
        except (TypeError, ValueError):
            score = 0.0
        signals = value.get("signals")
        if not isinstance(signals, list):
            signals = []
        return {**value, "score": score, "signals": signals}
    if isinstance(value, (int, float)):
        return {"score": float(value), "signals": []}
    return {"score": 0.0, "signals": []}


def _parse_vl_response(raw: str, *, expected_ids: list[str]) -> list[dict[str, Any]]:
    data = _load_json_payload(raw or "")
    if data is None:
        logger.warning(f"VL JSON parse failed: {(raw or '')[:200]}")
        return []

    images = data.get("images")
    if isinstance(images, dict):
        images = [images]
    if not isinstance(images, list):
        images = [data] if _looks_like_vl_item(data) else []

    items = [item for item in images if isinstance(item, dict)]
    by_id: dict[str, dict[str, Any]] = {}
    unmatched: list[dict[str, Any]] = []
    expected = {str(sid) for sid in expected_ids}
    for item in items:
        sid = str(item.get("source_id") or "").strip()
        if sid and sid in expected:
            by_id[sid] = item
        else:
            unmatched.append(item)

    out: list[dict[str, Any]] = []
    leftover = list(unmatched)
    for sid in expected_ids:
        item = by_id.get(sid)
        if item is None and leftover:
            item = dict(leftover.pop(0))
            item["source_id"] = sid
        if item is None:
            continue
        out.append(_normalize_vl_item(item))
    return out


def _normalize_vl_item(item: dict[str, Any]) -> dict[str, Any]:
    """Map legacy 7-dim payloads into editorial + empty per_aspect."""
    dims = dict(item.get("dimensions") or {})
    editorial = dict(item.get("editorial") or {})
    if "info_value" not in editorial and "information_value" in editorial:
        editorial["info_value"] = editorial.get("information_value")
    if "info_value" not in dims and "information_value" in dims:
        dims["information_value"] = dims.get("information_value")
        dims["info_value"] = dims.get("information_value")
    penalties = {str(row.get("reason") or "") for row in (item.get("penalties") or [])}
    role = editorial.get("image_role")
    if not role:
        role = "hero"
        if "chapter_title" in penalties:
            role = "chapter_title"
        elif "transition_decor" in penalties:
            role = "transition_decor"
        elif "logo_only" in penalties:
            role = "logo"
    figure = dims.get("figure_prominence") or {}
    named = editorial.get("named_figure") or "n/a"
    signals = figure.get("signals") or []
    if named in (None, "", "n/a") and signals and float(figure.get("score") or 0) >= 6:
        named = str(signals[0])
    item["editorial"] = {
        "topic_relevance": _coerce_scored_dim(
            editorial.get("topic_relevance") or dims.get("topic_relevance")
        ),
        "info_value": _coerce_scored_dim(
            editorial.get("info_value")
            or dims.get("info_value")
            or dims.get("information_value")
        ),
        "compliance": _coerce_scored_dim(editorial.get("compliance") or dims.get("compliance")),
        "image_role": role,
        "named_figure": named,
    }
    if dims:
        dims.setdefault("topic_relevance", item["editorial"]["topic_relevance"])
        dims.setdefault("information_value", item["editorial"]["info_value"])
        dims.setdefault("info_value", item["editorial"]["info_value"])
        dims.setdefault("compliance", item["editorial"]["compliance"])
        item["dimensions"] = dims
    item.setdefault("per_aspect", {})
    item.setdefault("intended_message", item.get("caption") or "")
    return item


def _call_vl_batch(
    *,
    client: Any,
    profile: dict[str, Any],
    prompt: str,
    images: list[tuple[str, Path]],
    max_edge_px: int,
    timeout_sec: int,
    max_tokens: int,
    use_json_mode: bool = True,
) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for source_id, path in images:
        content.append({"type": "text", "text": f"图片 ID: {source_id}"})
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": _encode_image_data_url(path, max_edge_px=max_edge_px)},
            }
        )

    request_kwargs: dict[str, Any] = {
        "model": profile["model"],
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": float(profile.get("temperature") if profile.get("temperature") is not None else 0.3),
        "timeout": timeout_sec,
    }
    if use_json_mode and profile.get("json_mode", True):
        request_kwargs["response_format"] = {"type": "json_object"}

    try:
        from services.model_config.token_usage import complete_chat

        response = complete_chat(
            client,
            kind="vision",
            profile=profile,
            task="image_score",
            **request_kwargs,
        )
    except Exception as exc:
        if "response_format" in request_kwargs:
            logger.debug(f"VL json_mode unsupported, retrying without it: {exc}")
            request_kwargs.pop("response_format", None)
            response = complete_chat(
                client,
                kind="vision",
                profile=profile,
                task="image_score",
                **request_kwargs,
            )
        else:
            raise

    raw = response.choices[0].message.content or ""
    expected_ids = [sid for sid, _ in images]
    parsed = _parse_vl_response(raw, expected_ids=expected_ids)
    if not parsed and raw.strip():
        logger.warning(
            f"VL response parsed empty for {len(images)} image(s); preview: {raw[:240]}"
        )
    return parsed


def _score_single_images(
    *,
    client: Any,
    profile: dict[str, Any],
    article_title: str,
    article_summary: str | None,
    keywords: list[str],
    content_excerpt: str | None,
    images: list[tuple[str, Path]],
    max_edge_px: int,
    timeout_sec: int,
    max_tokens: int,
    geometry_by_id: dict[str, dict] | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for source_id, path in images:
        prompt = _build_prompt(
            article_title=article_title,
            article_summary=article_summary,
            keywords=keywords,
            content_excerpt=content_excerpt,
            image_ids=[source_id],
            geometry_by_id=geometry_by_id,
        )
        try:
            batch = _call_vl_batch(
                client=client,
                profile=profile,
                prompt=prompt,
                images=[(source_id, path)],
                max_edge_px=max_edge_px,
                timeout_sec=timeout_sec,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            logger.warning(f"VL single call failed for {source_id}: {exc}")
            continue
        if batch:
            results.extend(batch)
    return results


def _resolve_vl_timeouts(vl_cfg: dict[str, Any], *, image_count: int) -> tuple[int, int]:
    """Return (batch_timeout_sec, single_timeout_sec)."""
    legacy = int(vl_cfg.get("request_timeout_sec", 60))
    single_timeout = int(vl_cfg.get("single_timeout_sec") or legacy)
    batch_timeout = int(vl_cfg.get("batch_timeout_sec") or max(legacy, single_timeout * 2))
    if image_count <= 1:
        return single_timeout, single_timeout
    return batch_timeout, single_timeout


def score_images_batch(
    *,
    article_title: str,
    article_summary: str | None,
    keywords: list[str],
    content_excerpt: str | None,
    images: list[tuple[str, Path]],
    config: dict[str, Any] | None = None,
    geometry_by_id: dict[str, dict] | None = None,
) -> list[dict[str, Any]]:
    """Score a batch of images. Each item in images is (source_id, local_path)."""
    if not images:
        return []

    client, profile = get_vision_client()
    if client is None or profile is None:
        raise RuntimeError("未配置可用的视觉模型（请填写 API Key 并启用）")

    cfg = config or load_image_scoring_config()
    vl_cfg = cfg.get("vl") or {}
    max_edge_px = int(vl_cfg.get("max_edge_px", 960))
    batch_timeout_sec, single_timeout_sec = _resolve_vl_timeouts(vl_cfg, image_count=len(images))
    max_tokens = _resolve_max_tokens(profile, image_count=len(images), vl_cfg=vl_cfg)
    max_retries = max(0, int(vl_cfg.get("max_retries", 1)))
    fallback_to_single = bool(vl_cfg.get("fallback_to_single", True))

    prompt = _build_prompt(
        article_title=article_title,
        article_summary=article_summary,
        keywords=keywords,
        content_excerpt=content_excerpt,
        image_ids=[sid for sid, _ in images],
        geometry_by_id=geometry_by_id,
    )

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            parsed = _call_vl_batch(
                client=client,
                profile=profile,
                prompt=prompt,
                images=images,
                max_edge_px=max_edge_px,
                timeout_sec=batch_timeout_sec,
                max_tokens=max_tokens,
            )
            if parsed:
                return parsed
            last_exc = RuntimeError("VL batch returned empty or unparseable JSON")
        except Exception as exc:
            last_exc = exc
            logger.warning(
                f"VL batch call failed (attempt {attempt + 1}/{max_retries + 1}, "
                f"{len(images)} images, timeout={batch_timeout_sec}s, max_tokens={max_tokens}): {exc}"
            )

    if len(images) <= 1 or not fallback_to_single:
        if last_exc is not None:
            logger.warning(f"VL scoring gave up after batch attempts: {last_exc}")
        return []

    logger.info(
        f"VL batch failed, falling back to single-image calls "
        f"({len(images)} images, timeout={single_timeout_sec}s each)"
    )
    return _score_single_images(
        client=client,
        profile=profile,
        article_title=article_title,
        article_summary=article_summary,
        keywords=keywords,
        content_excerpt=content_excerpt,
        images=images,
        max_edge_px=max_edge_px,
        timeout_sec=single_timeout_sec,
        max_tokens=max_tokens,
        geometry_by_id=geometry_by_id,
    )
