"""Tell the director which content-studio step to run next (brief + structured suggestions)."""
from __future__ import annotations

from typing import Any

# DSH tool name when it differs from internal skill id
_TOOL_BY_SKILL: dict[str, str] = {
    "select_playbook": "premium_select_playbook",
    "select_effects": "premium_select_effects",
    "write_copy": "premium_write_wechat",  # overwritten per pending part
    "narrate": "premium_narrate",
    "render": "premium_render",
    "export_podcast": "premium_export_podcast",
    "create_publish": "premium_create_publish_job",
    "review_frames": "premium_review_frames",
    "look_review_frame": "premium_look_review_frame",
    "describe_images": "premium_describe_images",
}

_COPY_TOOLS = (
    ("wechat", "premium_write_wechat"),
    ("xiaohongshu", "premium_write_xiaohongshu"),
    ("channels", "premium_write_channels"),
    ("image_prompts", "premium_write_image_prompts"),
)


def _text(value) -> str:
    return str(value or "").strip()


def _draft(plan: dict) -> dict:
    block = plan.get("viral_copy_draft")
    return dict(block) if isinstance(block, dict) else {}


def _viral_saved(plan: dict) -> bool:
    viral = plan.get("viral_copy")
    return bool(isinstance(viral, dict) and str(viral.get("dir") or "").strip())


def _has_lines(plan: dict) -> bool:
    return bool([row for row in plan.get("lines") or [] if isinstance(row, dict) and _text(row.get("text"))])


def _has_playbook(plan: dict) -> bool:
    playbook = plan.get("playbook")
    return bool(isinstance(playbook, dict) and _text(playbook.get("name")))


def _has_chapters(plan: dict) -> bool:
    chapters = plan.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        return False
    return all(_text(row.get("copy")) for row in chapters if isinstance(row, dict))


def _has_video(plan: dict) -> bool:
    return bool(_text(plan.get("video_path")))


def _khazix_requested(plan: dict, phrase: str) -> bool:
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    if _text(meta.get("copy_style")) == "khazix":
        return True
    p = phrase.lower()
    return any(token in phrase for token in ("卡兹克", "深度长文", "公众号长文")) or "khazix" in p


def _copy_part_missing(plan: dict) -> list[tuple[str, str]]:
    """(part_id, dsh_tool) still needed."""
    if _viral_saved(plan):
        return []
    draft = _draft(plan)
    missing: list[tuple[str, str]] = []
    wechat = draft.get("wechat") if isinstance(draft.get("wechat"), dict) else {}
    if not _text(wechat.get("body")):
        missing.append(("wechat", "premium_write_wechat"))
    xhs = draft.get("xiaohongshu") if isinstance(draft.get("xiaohongshu"), dict) else {}
    if not _text(xhs.get("body")):
        missing.append(("xiaohongshu", "premium_write_xiaohongshu"))
    channels = draft.get("channels") if isinstance(draft.get("channels"), dict) else {}
    if not _text(channels.get("hook")) or len(channels.get("segments") or []) < 2:
        missing.append(("channels", "premium_write_channels"))
    prompts = draft.get("image_prompts")
    has_916 = any(
        isinstance(row, dict) and _text(row.get("ratio")).replace("：", ":") == "9:16"
        for row in (prompts or [])
    )
    if not has_916:
        missing.append(("image_prompts", "premium_write_image_prompts"))
    return missing


def _action(
    skill: str,
    reason: str,
    *,
    tool: str = "",
    priority: int = 1,
    params_hint: dict | None = None,
    read_doc: str = "",
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "skill": skill,
        "tool": tool or _TOOL_BY_SKILL.get(skill, ""),
        "reason": reason,
        "priority": priority,
    }
    if params_hint:
        row["params_hint"] = params_hint
    if read_doc:
        row["read_doc"] = read_doc
    return row


def suggest_content_studio_actions(
    plan: dict,
    *,
    stage: str = "",
    user_phrase: str = "",
) -> dict[str, Any]:
    """Read-only routing for the director; does not enqueue or mutate plan."""
    actions: list[dict[str, Any]] = []
    phase = "research"
    extras: list[str] = []

    if not _has_lines(plan):
        phase = "research"
        actions.append(_action("open_article", "装入正文后再写口播", priority=1))
        actions.append(_action("find_related", "按图谱补充相关事实", priority=2))
        actions.append(
            _action(
                "write_copy",
                "写 plan 口播 lines 与 chapters.copy（剧本）",
                tool="",
                priority=3,
                read_doc="skills/content_studio_playbook.md",
            )
        )
    else:
        if not _has_playbook(plan):
            phase = "script"
            actions.append(
                _action(
                    "select_playbook",
                    "写口播计划前选定打法",
                    read_doc="skills/production_routes.md",
                )
            )
        if not _has_chapters(plan):
            phase = "script"
            actions.append(
                _action(
                    "write_copy",
                    "为每章补 chapters.copy，再按文案选特效",
                    tool="update_plan",
                    read_doc="skills/effect_library.md",
                )
            )
        elif not _has_playbook(plan):
            pass
        else:
            missing = _copy_part_missing(plan)
            if missing:
                phase = "copy"
                part, tool = missing[0]
                hint: dict[str, Any] = {}
                read_doc = "skills/viral_writer.md"
                if part == "wechat" and _khazix_requested(plan, user_phrase):
                    hint = {"wechat.style": "khazix"}
                    read_doc = "skills/khazix_wechat.md"
                actions.append(
                    _action(
                        "write_copy",
                        f"本轮只交 {part}，不要一次 premium_write_copy",
                        tool=tool,
                        params_hint=hint or None,
                        read_doc=read_doc,
                    )
                )
                for part, tool in missing[1:]:
                    actions.append(
                        _action(
                            "write_copy",
                            f"之后再交 {part}",
                            tool=tool,
                            priority=2,
                        )
                    )
            elif not _viral_saved(plan):
                phase = "copy"
                actions.append(
                    _action(
                        "write_copy",
                        "四份草稿已在 plan，合并落盘（若程序未自动合并）",
                        tool="",
                        priority=1,
                    )
                )
            else:
                phase = "post_copy"
                if not _text(plan.get("narration_path")) and stage in {"", "plan"}:
                    actions.append(_action("narrate", "文案已齐，生成配音", priority=1))
                elif _has_video(plan):
                    phase = "publish"
                    actions.append(
                        _action(
                            "review_frames",
                            "成片后检查封面/hook/CTA",
                            priority=1,
                            read_doc="skills/frame_review.md",
                        )
                    )
                    actions.append(
                        _action(
                            "create_publish",
                            "用户明确要求发布时再建发布任务；先看 publish_copy",
                            priority=2,
                        )
                    )
                else:
                    actions.append(_action("render", "配音就绪后出片", priority=1))

                extras.append(
                    "封面：读 plan.content_studio.cover_brief，用外置 guizang_cover 技能出图。"
                )
                extras.append("标题：读 plan.content_studio.title_suggestions。")

    if user_phrase and any(w in user_phrase for w in ("播客", "只要音频", "不要视频")):
        actions.append(
            _action("export_podcast", "用户要播客包；需先 narrate", priority=1, tool="premium_export_podcast")
        )

    if _has_lines(plan) and _has_chapters(plan) and phase == "research":
        phase = "script"

    next_step = actions[0] if actions else {}
    nxt = {
        "skill": next_step.get("skill", ""),
        "tool": next_step.get("tool", ""),
        "reason": next_step.get("reason", ""),
    }
    return {
        "phase": phase,
        "summary": _studio_summary_text(plan, stage=stage, user_phrase=user_phrase, next=nxt),
        "suggested_actions": actions,
        "next": nxt,
        "extras": extras,
        "enqueue_hint": "本工具只给建议。请导演自行调用 next.tool 或把 skill 写入 enqueue_skills，不要自动执行。",
    }


def _studio_summary_text(
    plan: dict,
    *,
    stage: str = "",
    user_phrase: str = "",
    next: dict | None = None,
) -> str:
    nxt = next or {}
    if _viral_saved(plan):
        lines = ["多平台文案已落盘。标题与封面 brief 在 plan.content_studio；侧栏可看。"]
        if stage in {"render", "narration", "avatar"} or _text(plan.get("video_path")):
            lines.append("若要发布：成片后看 publish_copy，用户明确要求再 create_publish。")
        elif _has_lines(plan) and stage == "plan":
            lines.append("文案齐全时可继续改 plan、narrate、render。")
        if user_phrase and any(w in user_phrase for w in ("播客", "只要音频", "不要视频")):
            lines.append("用户要音频：narrate 后 premium_export_podcast。")
        if nxt.get("tool"):
            lines.append(f"建议工具：{nxt['tool']}（{nxt.get('reason') or ''}）。")
        from services.premium_video.channels_plan import channels_plan_warnings

        for warning in channels_plan_warnings(plan):
            lines.append(f"视频号提醒：{warning}")
        return " ".join(lines)

    missing = _copy_part_missing(plan)
    lines = ["内容工作室（skills/content_studio_playbook.md）："]
    if not _has_lines(plan):
        lines.append(
            "先调研（open_article / find_related）→ 写 plan 口播与 chapters.copy（剧本）→ "
            "select_playbook → select_effects。"
        )
    elif not _has_chapters(plan):
        lines.append("口播已有，建议补 chapters.copy 再 select_effects。")
    elif missing:
        _part, tool = missing[0]
        extra = ""
        if _part == "wechat" and _khazix_requested(plan, user_phrase):
            extra = "（wechat.style=khazix，先读 skills/khazix_wechat.md）"
        lines.append(f"下一轮只调用一个文案工具：{tool}{extra}。不要 premium_write_copy 一次交齐。")
        if len(missing) > 1:
            lines.append(f"之后依次：{'、'.join(t for _, t in missing[1:])}。")
    else:
        lines.append("四份文案草稿齐了，可再 enqueue write_copy 合并落盘（若尚未自动合并）。")

    if user_phrase and any(w in user_phrase for w in ("播客", "只要音频", "不要视频")):
        lines.append("用户要音频：narrate 后调用 export_podcast（premium_export_podcast）。")
    if nxt.get("tool"):
        lines.append("可调 premium_studio_suggest 查看完整建议列表。")
    from services.premium_video.channels_plan import channels_plan_warnings

    for warning in channels_plan_warnings(plan):
        lines.append(f"视频号提醒：{warning}")
    return "\n".join(lines)


def studio_turn_brief(plan: dict, *, stage: str = "", user_phrase: str = "") -> str:
    """One paragraph for the director system/user context."""
    payload = suggest_content_studio_actions(plan, stage=stage, user_phrase=user_phrase)
    return payload.get("summary") or _studio_summary_text(
        plan, stage=stage, user_phrase=user_phrase, next=payload.get("next")
    )


def recommended_skill(plan: dict, *, user_phrase: str = "") -> str:
    """Single skill id for tooling/tests; empty if none."""
    payload = suggest_content_studio_actions(plan, user_phrase=user_phrase)
    return str((payload.get("next") or {}).get("skill") or "")