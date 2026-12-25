"""Keep WeChat, Xiaohongshu, Channels, and image prompts beside one premium film."""
from __future__ import annotations

import json
import re
from pathlib import Path

_CLAIM = re.compile(r"\d+(?:\.\d+)?(?:\s*(?:万|亿|%|％|元))|\d{3,}(?:\.\d+)?")
_EXTREME = ("绝对", "100%", "百分百", "史上最", "全网最", "独一无二", "世界第一", "第一名")
_WRITTEN = ("此外", "因此", "综上", "综上所述", "由此可见")
_LONG_LINE = 42


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def copy_dir(job_id: str) -> Path:
    from src.utils.paths import get_data_dir

    folder = get_data_dir() / "premium-videos" / str(job_id) / "copy"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def retain_viral_copy(plan: dict, previous: dict) -> dict:
    current = plan.get("viral_copy") if isinstance(plan.get("viral_copy"), dict) else {}
    if str(current.get("dir") or "").strip():
        return plan
    incoming = previous.get("viral_copy") if isinstance(previous.get("viral_copy"), dict) else {}
    if not str(incoming.get("dir") or "").strip():
        return plan
    kept = dict(plan)
    kept["viral_copy"] = dict(incoming)
    return kept


def _text(value) -> str:
    from services.premium_video.text_encoding import repair_utf8_mojibake

    return repair_utf8_mojibake(str(value or "").strip())


def _block(raw) -> dict:
    return raw if isinstance(raw, dict) else {}


def _claim_numbers(*parts: str) -> list[str]:
    found: list[str] = []
    for part in parts:
        for match in _CLAIM.findall(part or ""):
            number = match.strip()
            if number and number not in found:
                found.append(number)
    return found


def _missing_claims(source: str, *parts: str) -> list[str]:
    return [number for number in _claim_numbers(*parts) if number not in source]


def _titles(raw) -> list[dict]:
    rows = []
    for item in raw or []:
        if isinstance(item, str) and item.strip():
            rows.append({"text": item.strip(), "strategy": ""})
        elif isinstance(item, dict) and _text(item.get("text") or item.get("title")):
            rows.append({
                "text": _text(item.get("text") or item.get("title")),
                "strategy": _text(item.get("strategy")),
            })
    return rows


def _prompts(raw) -> tuple[list[dict], str]:
    prompts = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        prompt = _text(item.get("prompt"))
        if not prompt:
            continue
        prompts.append({
            "role": _text(item.get("role") or item.get("name") or "配图"),
            "ratio": _text(item.get("ratio") or "9:16").replace("：", ":").replace(" ", ""),
            "use": _text(item.get("use") or item.get("purpose")),
            "prompt": prompt,
        })
    if not prompts:
        return [], "还没有生图提示词。"
    if not any(row["ratio"] == "9:16" for row in prompts):
        return [], "还没有竖屏 9:16 的生图提示词。"
    return prompts, ""


def _channels(raw) -> tuple[dict, str]:
    block = _block(raw)
    hook = _text(block.get("hook"))
    cta = _text(block.get("cta"))
    segments = []
    for item in block.get("segments") or []:
        if not isinstance(item, dict):
            continue
        visual = _text(item.get("visual"))
        dialogue = _text(item.get("dialogue") or item.get("text"))
        if not visual or not dialogue:
            continue
        segments.append({"visual": visual, "dialogue": dialogue})
    if not hook:
        return {}, "视频号还没有开头钩子。"
    if len(segments) < 2:
        return {}, "视频号至少要有两段，每段分开写画面和台词。"
    if not cta:
        return {}, "视频号还没有结尾那一句。"
    for row in segments:
        if len(row["dialogue"]) > _LONG_LINE and "..." not in row["dialogue"] and "…" not in row["dialogue"]:
            return {}, "视频号有一句台词太长，拆成短句。"
    return {
        "title": _text(block.get("title")),
        "hook": hook,
        "segments": segments,
        "cta": cta,
        "purpose": _text(block.get("purpose")),
        "audience": _text(block.get("audience")),
    }, ""


def _spoken_text(channels: dict) -> str:
    parts = [channels.get("title"), channels.get("hook"), channels.get("cta")]
    parts.extend(row["dialogue"] for row in channels.get("segments") or [])
    return "\n".join(_text(part) for part in parts if _text(part))


def _spoken_problems(source: str, spoken: str) -> str:
    extremes = [word for word in _EXTREME if word in spoken and word not in source]
    if extremes:
        return f"这些说法不在来源正文里：{'、'.join(extremes)}。"
    written = [word for word in _WRITTEN if word in spoken]
    if written:
        return f"口播里还有书面连接词：{'、'.join(written)}。改成短句。"
    return ""


def _article_text(session, job) -> str:
    if session is None:
        return ""
    from services.premium_video.playbook_choice import material_for_ranking

    title, content = material_for_ranking(session, job)
    return f"{title}\n{content}".strip()


def _write_platform(path: Path, *, kind: str, block: dict) -> None:
    titles = _titles(block.get("titles"))
    lines = [
        f"# {_text(block.get('title')) or kind}",
        "",
        f"> 平台：{kind}",
        "",
        _text(block.get("body")),
        "",
        "## 备选标题",
        "",
    ]
    if titles:
        for index, row in enumerate(titles, start=1):
            strategy = f" — 策略：{row['strategy']}" if row["strategy"] else ""
            lines.append(f"{index}. {row['text']}{strategy}")
    else:
        lines.append("没有另给标题。")
    tags = [_text(tag) for tag in (block.get("tags") or []) if _text(tag)]
    if tags:
        lines.extend(["", "## 标签", "", " ".join(f"#{tag}" for tag in tags)])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _write_prompts(path: Path, prompts: list[dict]) -> None:
    lines = ["# 生图提示词", ""]
    for index, row in enumerate(prompts, start=1):
        lines.append(f"## {index}. {row['role']} · {row['ratio']}")
        if row["use"]:
            lines.append(f"作用：{row['use']}")
        lines.extend(["", row["prompt"], ""])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _write_channels(path: Path, channels: dict) -> None:
    lines = [
        f"# {_text(channels.get('title')) or '视频号口播'}",
        "",
        "> 平台：微信视频号",
    ]
    notes = [part for part in (_text(channels.get("purpose")), _text(channels.get("audience"))) if part]
    if notes:
        lines.append("> 从文章读到：" + "；".join(notes))
    lines.extend(["", "## 开头", "", channels["hook"], ""])
    for index, row in enumerate(channels["segments"], start=1):
        lines.extend([
            f"## {index}",
            "",
            f"画面：{row['visual']}",
            f"台词：{row['dialogue']}",
            "",
        ])
    lines.extend(["## 结尾", "", channels["cta"], ""])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _plan_copy_draft(plan: dict) -> dict:
    block = plan.get("viral_copy_draft")
    return dict(block) if isinstance(block, dict) else {}


def _merge_copy_draft(draft: dict, params: dict) -> tuple[dict, str]:
    merged = dict(draft)
    if "wechat" in params:
        wechat = _block(params.get("wechat"))
        if not _text(wechat.get("body")):
            return merged, "公众号正文是空的。"
        merged["wechat"] = wechat
    if "xiaohongshu" in params:
        xiaohongshu = _block(params.get("xiaohongshu"))
        if not _text(xiaohongshu.get("body")):
            return merged, "小红书正文是空的。"
        merged["xiaohongshu"] = xiaohongshu
    if "channels" in params:
        channels, channel_error = _channels(params.get("channels"))
        if channel_error:
            return merged, channel_error
        merged["channels"] = channels
    if "image_prompts" in params:
        prompts, prompt_error = _prompts(params.get("image_prompts"))
        if prompt_error:
            return merged, prompt_error
        merged["image_prompts"] = prompts
    return merged, ""


def _copy_parts_pending(draft: dict) -> list[str]:
    missing: list[str] = []
    if not _text(_block(draft.get("wechat")).get("body")):
        missing.append("公众号")
    if not _text(_block(draft.get("xiaohongshu")).get("body")):
        missing.append("小红书")
    channels, channel_error = _channels(draft.get("channels"))
    if channel_error:
        missing.append("视频号口播")
    prompts, prompt_error = _prompts(draft.get("image_prompts"))
    if prompt_error:
        missing.append("生图提示词")
    return missing


def copy_turn_brief(plan: dict) -> str:
    viral = plan.get("viral_copy") if isinstance(plan.get("viral_copy"), dict) else {}
    if str(viral.get("dir") or "").strip():
        try:
            portrait = int(viral.get("portrait_count") or 0)
        except (TypeError, ValueError):
            portrait = 0
        channels = "视频号口播已留下。" if str(viral.get("channels") or "").strip() else ""
        return f"多平台文案已留下。{channels}竖屏生图提示词 {portrait} 条，目录：{viral.get('dir')}。"
    draft = _plan_copy_draft(plan)
    if draft:
        pending = _copy_parts_pending(draft)
        if pending:
            return f"多平台文案写了一半。还差：{'、'.join(pending)}。按 skills/viral_writer.md 继续分平台交稿。"
    return ""


def save_viral_copy(session, job, params: dict | None, *, source_text: str = "") -> dict:
    params = params or {}
    plan = _load(getattr(job, "plan_json", None))
    existing = plan.get("viral_copy") if isinstance(plan.get("viral_copy"), dict) else {}
    if str(existing.get("dir") or "").strip():
        return {
            "ok": True,
            "note": "多平台文案已经留过了。要继续改口播计划可以直接写 plan。",
            "files": existing,
        }
    draft, merge_error = _merge_copy_draft(_plan_copy_draft(plan), params)
    if merge_error:
        return {"ok": False, "note": merge_error, "files": {}}
    from services.premium_video.humanize_copy import humanize_draft

    wechat_block = _block(draft.get("wechat"))
    style = _text(wechat_block.get("style"))
    draft = humanize_draft(draft, style=style)
    if style == "khazix":
        meta = dict(plan.get("meta") or {}) if isinstance(plan.get("meta"), dict) else {}
        meta["copy_style"] = "khazix"
        plan["meta"] = meta
    pending = _copy_parts_pending(draft)
    if pending:
        plan["viral_copy_draft"] = draft
        from services.premium_video.cover_brief import sync_content_studio
        from services.premium_video.jobs import update_plan

        plan["content_studio"] = sync_content_studio(plan, str(job.id), persist=False)
        update_plan(job, plan)
        saved = [name for name in ("公众号", "小红书", "视频号口播", "生图提示词") if name not in pending]
        if saved:
            note = f"已记下{'、'.join(saved)}。还差：{'、'.join(pending)}。"
        else:
            note = f"还差：{'、'.join(pending)}。"
        return {"ok": True, "note": note, "files": {}, "partial": True}
    wechat = _block(draft.get("wechat"))
    xiaohongshu = _block(draft.get("xiaohongshu"))
    if not _text(wechat.get("body")):
        return {"ok": False, "note": "公众号正文是空的。", "files": {}}
    if not _text(xiaohongshu.get("body")):
        return {"ok": False, "note": "小红书正文是空的。", "files": {}}
    prompts, prompt_error = _prompts(draft.get("image_prompts"))
    if prompt_error:
        return {"ok": False, "note": prompt_error, "files": {}}
    channels, channel_error = _channels(draft.get("channels"))
    if channel_error:
        return {"ok": False, "note": channel_error, "files": {}}
    source = source_text.strip() or _article_text(session, job)
    if not source:
        return {"ok": False, "note": "还没有来源正文。先装入文章再写文案。", "files": {}}
    spoken = _spoken_text(channels)
    missing = _missing_claims(
        source,
        _text(wechat.get("title")),
        _text(wechat.get("body")),
        _text(xiaohongshu.get("title")),
        _text(xiaohongshu.get("body")),
        " ".join(row["text"] for row in _titles(wechat.get("titles"))),
        " ".join(row["text"] for row in _titles(xiaohongshu.get("titles"))),
        spoken,
    )
    if missing:
        shown = "、".join(missing[:6])
        return {"ok": False, "note": f"这些数字不在来源正文里：{shown}。", "files": {}}
    spoken_error = _spoken_problems(source, spoken)
    if spoken_error:
        return {"ok": False, "note": spoken_error, "files": {}}
    folder = copy_dir(str(job.id))
    _write_platform(folder / "wechat.md", kind="微信公众号", block=wechat)
    _write_platform(folder / "xiaohongshu.md", kind="小红书", block=xiaohongshu)
    _write_channels(folder / "channels.md", channels)
    (folder / "channels.json").write_text(
        json.dumps(channels, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _write_prompts(folder / "image_prompts.md", prompts)
    (folder / "image_prompts.json").write_text(
        json.dumps(prompts, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    portrait = sum(1 for row in prompts if row["ratio"] == "9:16")
    plan = _load(getattr(job, "plan_json", None))
    plan.pop("viral_copy_draft", None)
    plan["viral_copy"] = {
        "dir": str(folder),
        "wechat": str(folder / "wechat.md"),
        "xiaohongshu": str(folder / "xiaohongshu.md"),
        "channels": str(folder / "channels.md"),
        "image_prompts": str(folder / "image_prompts.md"),
        "portrait_count": portrait,
        "prompt_count": len(prompts),
    }
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
    try:
        from services.premium_video.cover_brief import sync_content_studio
        from services.premium_video.publish_copy import sync_publish_copy

        studio = sync_content_studio(plan, str(job.id), persist=True)
        plan["content_studio"] = studio
        update_plan(job, plan)
        sync_publish_copy(session, job, persist=True, llm=False)
    except Exception:
        pass
    note = (
        f"已留下公众号、小红书、视频号口播和 {len(prompts)} 条生图提示词，其中竖屏 9:16 有 {portrait} 条。"
        f"文件在 {folder}。"
    )
    return {"ok": True, "note": note, "files": plan["viral_copy"]}
