"""Publish cover brief for Guizang / manual design tools."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from services.premium_video.title_suggestions import build_title_suggestions

_CHANNELS_AVOID = ("AI 人脸", "四宫格", "满屏字")


def _text(value) -> str:
    return str(value or "").strip()


def cover_dir(job_id: str) -> Path:
    from src.utils.paths import get_data_dir

    folder = get_data_dir() / "premium-videos" / str(job_id) / "cover"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _cover_prompts(draft: dict) -> list[dict]:
    prompts = []
    for item in draft.get("image_prompts") or []:
        if not isinstance(item, dict):
            continue
        ratio = _text(item.get("ratio")).replace("：", ":")
        role = _text(item.get("role"))
        if ratio in {"9:16", "3:4", "2.35:1", "21:9"} or "封面" in role or "cover" in role.lower():
            prompts.append({
                "role": role or "封面",
                "ratio": ratio or "9:16",
                "prompt": _text(item.get("prompt")),
                "use": _text(item.get("use") or item.get("purpose")),
            })
    return prompts


def _channels_cover_block(plan: dict, title_line: str) -> dict[str, Any]:
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    base = {
        "cover_style": "dark_bold",
        "avoid": list(_CHANNELS_AVOID),
    }
    if str(meta.get("platform") or "") != "wechat_channels":
        return {**base, "cover_text": "", "cover_subject": "", "series_badge": ""}
    cover_text = _text(meta.get("cover_text"))
    if not cover_text:
        cover_text = (title_line or "")[:6]
    return {
        **base,
        "cover_text": cover_text,
        "cover_subject": _text(meta.get("cover_subject")),
        "series_badge": _text(meta.get("series")),
    }


def build_cover_brief(plan: dict, *, job_id: str) -> dict[str, Any]:
    draft = plan.get("viral_copy_draft")
    draft = dict(draft) if isinstance(draft, dict) else {}
    channels = draft.get("channels") if isinstance(draft.get("channels"), dict) else {}
    wechat = draft.get("wechat") if isinstance(draft.get("wechat"), dict) else {}
    xhs = draft.get("xiaohongshu") if isinstance(draft.get("xiaohongshu"), dict) else {}

    hook = _text(channels.get("hook"))
    if not hook:
        lines = plan.get("lines") or []
        if lines and isinstance(lines[0], dict):
            hook = _text(lines[0].get("text"))[:80]

    titles = build_title_suggestions(plan)
    title_line = _text(wechat.get("title")) or _text(xhs.get("title")) or _text(plan.get("title"))
    if not title_line and titles.get("candidates"):
        title_line = titles["candidates"][0].get("text") or ""

    brief = {
        "job_id": str(job_id),
        "title_line": title_line,
        "hook": hook,
        "subtitle": _text(channels.get("purpose") or plan.get("title")),
        "palette_hint": "editorial-slate",
        "tone": "news",
        "sizes": [
            {"id": "channels_vertical", "label": "视频号/竖屏", "ratio": "9:16", "pixels": "1080x1920"},
            {"id": "wechat_header", "label": "公众号头图", "ratio": "21:9", "pixels": "建议 900×383"},
            {"id": "wechat_square", "label": "公众号方图", "ratio": "1:1", "pixels": "建议 900×900"},
            {"id": "xiaohongshu", "label": "小红书封面", "ratio": "3:4", "pixels": "建议 1080×1440"},
        ],
        "title_candidates": titles.get("candidates") or [],
        "image_prompts": _cover_prompts(draft),
        "guizang_skill": "npx skills add op7418/guizang-social-card-skill",
        "notes": "见 skills/guizang_cover.md；不自动改 Remotion 片头。",
    }
    brief["channels_cover"] = _channels_cover_block(plan, title_line)
    return brief


def write_cover_brief(plan: dict, job_id: str) -> Path:
    brief = build_cover_brief(plan, job_id=job_id)
    folder = cover_dir(job_id)
    (folder / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
    prompts_path = folder / "prompts.json"
    prompts_path.write_text(
        json.dumps(brief.get("image_prompts") or [], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    md = [
        "# 封面制作 brief",
        "",
        f"- 主标题：{brief.get('title_line') or '（待补）'}",
        f"- 封面大字：{_text((brief.get('channels_cover') or {}).get('cover_text')) or '（待补）'}",
        f"- Hook：{brief.get('hook') or '（待补）'}",
        "",
        "## 尺寸",
        "",
    ]
    for row in brief.get("sizes") or []:
        md.append(f"- {row.get('label')} · {row.get('ratio')} · {row.get('pixels')}")
    md.extend([
        "",
        "## 归藏（可选）",
        "",
        brief.get("guizang_skill") or "",
        "",
        "详细说明见工作区 skills/guizang_cover.md。",
    ])
    (folder / "README.md").write_text("\n".join(md).strip() + "\n", encoding="utf-8")
    return folder


def sync_content_studio(plan: dict, job_id: str, *, persist: bool = False) -> dict[str, Any]:
    from services.premium_video.title_suggestions import build_title_suggestions

    studio = {
        "title_suggestions": build_title_suggestions(plan),
        "cover_brief": build_cover_brief(plan, job_id=job_id),
        "copy_style": _text((plan.get("meta") or {}).get("copy_style")),
    }
    if persist:
        plan = dict(plan)
        plan["content_studio"] = studio
        write_cover_brief(plan, job_id)
    return studio