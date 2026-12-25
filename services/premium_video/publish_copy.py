"""Per-platform publish title, summary, and tags for finished premium cuts."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from services.publishing.metadata_bridge import PublishDraftMetadata, draft_to_publish_fields, normalize_wechat_title
from services.publishing.platform_capabilities import can_video_publish
from services.publishing.registry import get_platform_config, list_platforms
from src.db.models.premium_video import PremiumVideoJob

_HASHTAG = re.compile(r"#\S+")


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _text(value) -> str:
    from services.premium_video.text_encoding import repair_utf8_mojibake

    return repair_utf8_mojibake(str(value or "").strip())


def _clip(text: str, limit: int) -> str:
    text = _text(text)
    if limit <= 0 or len(text) <= limit:
        return text
    cut = text[:limit]
    if limit > 3 and not cut.endswith(("…", "...")):
        cut = cut.rstrip("，。！？、；： ") + "…"
    return cut


def _tags(raw, *, max_tags: int) -> list[str]:
    if isinstance(raw, str):
        parts = re.split(r"[,，\s#]+", raw)
    elif isinstance(raw, list):
        parts = [str(item) for item in raw]
    else:
        parts = []
    seen: set[str] = set()
    tags: list[str] = []
    for item in parts:
        token = _text(item).lstrip("#")
        if not token or token in seen:
            continue
        seen.add(token)
        tags.append(token)
        if len(tags) >= max_tags:
            break
    return tags


def _first_title(block: dict) -> str:
    title = _text(block.get("title"))
    if title:
        return title
    for item in block.get("titles") or []:
        if isinstance(item, str) and _text(item):
            return _text(item)
        if isinstance(item, dict):
            row = _text(item.get("text") or item.get("title"))
            if row:
                return row
    return ""


def _body_excerpt(body: str, *, max_len: int = 280) -> str:
    text = _text(body)
    if not text:
        return ""
    chunks = [chunk.strip() for chunk in re.split(r"\n{2,}", text) if chunk.strip()]
    if not chunks:
        return _clip(text, max_len)
    return _clip(chunks[0], max_len)


def _plan_lines_summary(plan: dict, *, max_len: int) -> str:
    lines = [ _text(row.get("text")) for row in plan.get("lines") or [] if isinstance(row, dict) ]
    lines = [line for line in lines if line]
    if not lines:
        return ""
    return _clip(" ".join(lines[:3]), max_len)


def video_publish_platforms() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in list_platforms():
        pid = str(row.get("id") or "").strip()
        if not pid or not row.get("enabled", True):
            continue
        if not can_video_publish(pid):
            continue
        limits = dict(row.get("limits") or {})
        rows.append(
            {
                "id": pid,
                "display_name": str(row.get("display_name") or pid),
                "limits": limits,
            }
        )
    return rows


def _read_channels_file(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def material_blocks(plan: dict) -> dict[str, dict]:
    """WeChat / Xiaohongshu / Channels blocks from draft or saved copy."""
    draft = plan.get("viral_copy_draft")
    draft = dict(draft) if isinstance(draft, dict) else {}
    viral = plan.get("viral_copy")
    viral = dict(viral) if isinstance(viral, dict) else {}
    blocks = {
        "wechat": dict(draft.get("wechat") or {}) if isinstance(draft.get("wechat"), dict) else {},
        "xiaohongshu": dict(draft.get("xiaohongshu") or {}) if isinstance(draft.get("xiaohongshu"), dict) else {},
        "channels": dict(draft.get("channels") or {}) if isinstance(draft.get("channels"), dict) else {},
    }
    channels_path = str(viral.get("dir") or "").strip()
    if channels_path:
        channels_json = Path(channels_path) / "channels.json"
        from_disk = _read_channels_file(channels_json)
        if from_disk:
            blocks["channels"] = from_disk
    if not blocks["channels"] and isinstance(plan.get("channels"), dict):
        blocks["channels"] = dict(plan["channels"])
    return blocks


def _douyin_style_title(*parts: str, limit: int) -> str:
    for part in parts:
        text = _text(part)
        if text:
            return _clip(text.replace("\n", " "), limit)
    return ""


def _summary_hook_cta(channels: dict, *, max_len: int) -> str:
    hook = _text(channels.get("hook"))
    cta = _text(channels.get("cta"))
    dialogues = [
        _text(row.get("dialogue") or row.get("text"))
        for row in channels.get("segments") or []
        if isinstance(row, dict)
    ]
    dialogues = [line for line in dialogues if line]
    pieces = [hook]
    if dialogues:
        pieces.append(dialogues[0])
    if cta and cta not in pieces:
        pieces.append(cta)
    return _clip("\n".join(piece for piece in pieces if piece), max_len)


_PLATFORM_HINTS = {
    "wechat_channels": "视频号标题宜短、无标点；简介可写钩子与要点，标签贴近选题。",
    "douyin": "抖音标题要有钩子、宜口语；简介前两句决定完播，标签少而准。",
    "kuaishou": "快手标题接地气、信息清楚；简介像跟朋友讲一件事，标签别堆满。",
    "xiaohongshu": "小红书标题 20 字内要有情绪或利益点；简介像笔记导语，标签利于搜索。",
}


def build_platform_entry(
    platform_id: str,
    *,
    plan: dict,
    blocks: dict[str, dict],
    limits: dict,
) -> dict[str, Any]:
    max_title = int(limits.get("max_title_length") or 30)
    max_tags = int(limits.get("max_tags") or 10)
    max_desc = int(limits.get("max_description_length") or 1000)
    wechat = blocks.get("wechat") or {}
    xhs = blocks.get("xiaohongshu") or {}
    channels = blocks.get("channels") or {}
    wechat_title = _first_title(wechat)
    xhs_title = _first_title(xhs)
    channel_title = _text(channels.get("title"))
    hook = _text(channels.get("hook"))
    combined_tags = _tags(wechat.get("tags"), max_tags=max_tags * 2) + _tags(xhs.get("tags"), max_tags=max_tags * 2)

    if platform_id == "wechat_channels":
        raw_title = channel_title or wechat_title or xhs_title or _text(plan.get("title"))
        title = normalize_wechat_title(raw_title or hook, max_title_length=max_title)
        draft = PublishDraftMetadata(
            short_title=title,
            main_line1=raw_title,
            sub_title=_text(channels.get("purpose")),
            summary=_body_excerpt(wechat.get("body") or "", max_len=min(max_desc, 400)),
            tags=combined_tags,
        )
        mapped = draft_to_publish_fields(
            draft,
            max_title_length=max_title,
            max_tags=max_tags,
            platform_id=platform_id,
        )
        summary = mapped["description"] or _summary_hook_cta(channels, max_len=max_desc)
        if not summary:
            summary = _plan_lines_summary(plan, max_len=max_desc)
        tags = mapped["tags"] or _tags(combined_tags, max_tags=max_tags)
        source = "channels" if channel_title or hook else ("wechat" if wechat_title else "plan")

    elif platform_id == "xiaohongshu":
        raw_title = xhs_title or channel_title or wechat_title or hook
        title = _clip(raw_title.replace("\n", " "), max_title)
        summary = _body_excerpt(xhs.get("body") or "", max_len=min(max_desc, 500))
        if not summary:
            summary = _summary_hook_cta(channels, max_len=min(max_desc, 500))
        if not summary:
            summary = _plan_lines_summary(plan, max_len=min(max_desc, 500))
        summary = _HASHTAG.sub("", summary).strip()
        tags = _tags(xhs.get("tags") or combined_tags, max_tags=max_tags)
        source = "xiaohongshu" if xhs_title or xhs.get("body") else "derived"

    elif platform_id == "douyin":
        title = _douyin_style_title(hook, channel_title, xhs_title, wechat_title, limit=max_title)
        if not title:
            title = _clip(_text(plan.get("title")), max_title)
        summary = _summary_hook_cta(channels, max_len=min(max_desc, 300))
        if not summary:
            summary = _plan_lines_summary(plan, max_len=min(max_desc, 300))
        tags = _tags(xhs.get("tags") or wechat.get("tags"), max_tags=max_tags)
        source = "channels" if hook else "derived"

    elif platform_id == "kuaishou":
        title = _douyin_style_title(channel_title, hook, wechat_title, xhs_title, limit=max_title)
        if not title:
            title = _clip(_text(plan.get("title")), max_title)
        summary = _summary_hook_cta(channels, max_len=min(max_desc, 400))
        if not summary:
            summary = _body_excerpt(wechat.get("body") or xhs.get("body") or "", max_len=min(max_desc, 400))
        if not summary:
            summary = _plan_lines_summary(plan, max_len=min(max_desc, 400))
        tags = _tags(wechat.get("tags") or xhs.get("tags"), max_tags=max_tags)
        source = "channels" if channel_title or hook else "derived"

    else:
        title = _clip(wechat_title or channel_title or _text(plan.get("title")), max_title)
        summary = _plan_lines_summary(plan, max_len=max_desc)
        tags = _tags(combined_tags, max_tags=max_tags)
        source = "derived"

    return {
        "platform_id": platform_id,
        "title": title,
        "summary": _clip(summary, max_desc),
        "tags": tags,
        "source": source,
        "hint": _PLATFORM_HINTS.get(platform_id, ""),
        "limits": {
            "max_title_length": max_title,
            "max_description_length": max_desc,
            "max_tags": max_tags,
        },
    }


def build_all_publish_copy(plan: dict) -> dict[str, Any]:
    blocks = material_blocks(plan)
    platforms = video_publish_platforms()
    entries = []
    for row in platforms:
        pid = row["id"]
        limits = row.get("limits") or {}
        try:
            cfg = get_platform_config(pid)
            limits = dict(cfg.get("limits") or limits)
            display = str(cfg.get("display_name") or row.get("display_name") or pid)
        except Exception:
            display = str(row.get("display_name") or pid)
        item = build_platform_entry(pid, plan=plan, blocks=blocks, limits=limits)
        item["display_name"] = display
        entries.append(item)
    from services.premium_video.channels_kit import build_channels_kit

    return {
        "platforms": entries,
        "blocks_ready": bool(blocks.get("channels") or blocks.get("wechat") or blocks.get("xiaohongshu")),
        "channels_kit": build_channels_kit(plan),
    }


def sync_publish_copy(
    session: Session | None,
    job: PremiumVideoJob,
    *,
    persist: bool = True,
    llm: bool = False,
) -> dict[str, Any]:
    """Refresh plan.publish_copy from viral copy + plan fallbacks."""
    plan = _load(getattr(job, "plan_json", None))
    payload = build_all_publish_copy(plan)
    if llm and session is not None:
        refined = _llm_refine(session, job, plan, payload)
        if refined:
            payload = refined
    if persist:
        plan["publish_copy"] = payload
        from services.premium_video.jobs import update_plan

        update_plan(job, plan)
        if session is not None:
            session.add(job)
    return payload


def publish_copy_for_client(plan: dict) -> dict[str, Any]:
    stored = plan.get("publish_copy")
    if isinstance(stored, dict) and stored.get("platforms"):
        return stored
    return build_all_publish_copy(plan)


def _llm_refine(session: Session, job: PremiumVideoJob, plan: dict, payload: dict) -> dict | None:
    """Optional LLM pass; returns None when model is unavailable."""
    try:
        from services.premium_video.playbook_choice import material_for_ranking
        from services.model_config.registry import get_language_client
        from services.model_config.token_usage import complete_chat
    except ImportError:
        return None

    title, content = material_for_ranking(session, job)
    source = f"{title}\n{content}".strip()
    if not source:
        return None
    client, profile = get_language_client()
    if client is None or not profile:
        return None
    platform_lines = []
    for row in payload.get("platforms") or []:
        limits = row.get("limits") or {}
        platform_lines.append(
            f"- {row.get('platform_id')}: 标题≤{limits.get('max_title_length')}字, "
            f"摘要≤{limits.get('max_description_length')}字, 标签≤{limits.get('max_tags')}个; "
            f"特点：{row.get('hint') or ''}"
        )
    prompt = (
        "你是短视频多平台发布文案编辑。根据来源稿与当前草稿，为每个平台输出 JSON 数组，"
        "每项含 platform_id、title、summary、tags（字符串数组）。遵守字数与平台语气，不要编造数字。\n\n"
        f"来源稿：\n{source[:6000]}\n\n当前草稿：\n{json.dumps(payload.get('platforms') or [], ensure_ascii=False)[:4000]}\n\n"
        f"平台要求：\n" + "\n".join(platform_lines)
    )
    try:
        response = complete_chat(
            client,
            kind="language",
            profile=profile,
            task="premium_publish_copy",
            model=str(profile.get("model") or "gpt-4o-mini"),
            messages=[
                {"role": "system", "content": "只输出 JSON 数组，不要 markdown。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.4,
        )
        text = (response.choices[0].message.content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        rows = json.loads(text)
    except Exception:
        return None
    if not isinstance(rows, list):
        return None
    by_id = {str(row.get("platform_id")): row for row in rows if isinstance(row, dict)}
    merged = dict(payload)
    updated: list[dict] = []
    for row in payload.get("platforms") or []:
        pid = row.get("platform_id")
        patch = by_id.get(str(pid)) or {}
        limits = row.get("limits") or {}
        max_title = int(limits.get("max_title_length") or 30)
        max_desc = int(limits.get("max_description_length") or 1000)
        max_tags = int(limits.get("max_tags") or 10)
        item = dict(row)
        if _text(patch.get("title")):
            title = _text(patch.get("title"))
            if pid == "wechat_channels":
                title = normalize_wechat_title(title, max_title_length=max_title)
            else:
                title = _clip(title, max_title)
            item["title"] = title
        if _text(patch.get("summary")):
            item["summary"] = _clip(_text(patch.get("summary")), max_desc)
        if patch.get("tags"):
            item["tags"] = _tags(patch.get("tags"), max_tags=max_tags)
        item["source"] = "llm"
        updated.append(item)
    merged["platforms"] = updated
    return merged
