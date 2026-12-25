"""Sample a finished film and look at the frames where each chapter effect is visible."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from services.premium_video.effect_library import EFFECTS, chapters_by_line
from services.premium_video.channels_plan import share_line_warning
from services.premium_video.render_props import build_narrated_cut_props

_MAX_FRAMES = 8
_DEDupe_EPS = 0.12


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _into_clip(duration: float) -> float:
    if duration <= 0.3:
        return duration * 0.5
    return min(max(duration * 0.45, 0.4), duration - 0.08)


def _point_from_clip(clip: dict, chapter: dict, *, second: float, slot: str = "") -> dict:
    effect = str(chapter.get("effect") or clip.get("effect") or "image_entrance")
    row = {
        "line_id": str(clip.get("id") or ""),
        "second": round(float(second), 3),
        "effect": effect,
        "effect_label": EFFECTS.get(effect, {}).get("label") or "配图入场",
        "chapter": str(chapter.get("title") or ""),
        "copy": str(chapter.get("copy") or "")[:180],
        "headline": str(chapter.get("headline") or clip.get("effect_headline") or "")[:40],
        "spoken": str(clip.get("text") or "")[:80],
    }
    if slot:
        row["slot"] = slot
    return row


def _line_sample_points(plan: dict, props: dict) -> list[dict]:
    """Mid-clip samples per spoken line (before chapter thinning)."""
    chapter_of = chapters_by_line(plan)
    points: list[dict] = []
    for clip in props.get("clips") or []:
        if not isinstance(clip, dict):
            continue
        duration = float(clip.get("duration") or 0)
        if duration < 0.2:
            continue
        chapter = chapter_of.get(str(clip.get("id") or "")) or {}
        points.append(
            _point_from_clip(
                clip,
                chapter,
                second=float(clip.get("start") or 0) + _into_clip(duration),
            )
        )
    return points


def _chapter_midpoints(line_points: list[dict]) -> list[dict]:
    if len(line_points) <= _MAX_FRAMES:
        return line_points
    groups: list[list[dict]] = []
    current: list[dict] = []
    last = ""
    for point in line_points:
        key = point["chapter"] or point["line_id"]
        if current and key != last:
            groups.append(current)
            current = []
        current.append(point)
        last = key
    if current:
        groups.append(current)
    return [group[len(group) // 2] for group in groups]


def _anchor_points(plan: dict, clips: list[dict], chapter_of: dict) -> list[dict]:
    if not clips:
        return []
    first = clips[0]
    last = clips[-1]
    first_ch = chapter_of.get(str(first.get("id") or "")) or {}
    last_ch = chapter_of.get(str(last.get("id") or "")) or {}
    anchors = [
        _point_from_clip(first, first_ch, second=0.0, slot="cover"),
    ]
    hook_second = min(0.5, max(0.05, float(first.get("duration") or 1) * 0.35))
    anchors.append(_point_from_clip(first, first_ch, second=hook_second, slot="hook"))
    last_dur = float(last.get("duration") or 0)
    if last_dur < 0.2:
        cta_second = float(last.get("start") or 0)
    else:
        cta_second = float(last.get("start") or 0) + _into_clip(last_dur)
    anchors.append(_point_from_clip(last, last_ch, second=cta_second, slot="cta"))
    return anchors


def _too_close(second: float, others: list[dict]) -> bool:
    return any(abs(second - float(row["second"])) < _DEDupe_EPS for row in others)


def _dedupe_points(points: list[dict]) -> list[dict]:
    ordered = sorted(points, key=lambda row: float(row["second"]))
    kept: list[dict] = []
    for point in ordered:
        if _too_close(float(point["second"]), kept):
            continue
        kept.append(point)
    return kept


def _cap_frames(anchors: list[dict], extras: list[dict]) -> list[dict]:
    must = list(anchors)
    reserved = {float(row["second"]) for row in must}
    pool = [
        row
        for row in extras
        if not _too_close(float(row["second"]), must)
        and float(row["second"]) not in reserved
    ]
    budget = _MAX_FRAMES - len(must)
    if budget <= 0:
        return sorted(must, key=lambda row: float(row["second"]))[:_MAX_FRAMES]
    if len(pool) <= budget:
        merged = must + pool
    else:
        step = len(pool) / budget
        sampled = [pool[min(int(index * step), len(pool) - 1)] for index in range(budget)]
        merged = must + sampled
    return sorted(_dedupe_points(merged), key=lambda row: float(row["second"]))[:_MAX_FRAMES]


def choose_frames(plan: dict, props: dict) -> list[dict]:
    """Cover (t=0), hook, CTA, plus chapter samples; at most _MAX_FRAMES."""
    clips = [row for row in (props.get("clips") or []) if isinstance(row, dict)]
    chapter_of = chapters_by_line(plan)
    line_points = _line_sample_points(plan, props)
    anchors = _anchor_points(plan, clips, chapter_of)
    if not line_points and anchors:
        return anchors[:_MAX_FRAMES]
    if len(line_points) <= _MAX_FRAMES and len(anchors) + len(line_points) <= _MAX_FRAMES:
        merged = anchors + [p for p in line_points if not _too_close(float(p["second"]), anchors)]
        return sorted(_dedupe_points(merged), key=lambda row: float(row["second"]))
    mids = _chapter_midpoints(line_points)
    extras = [p for p in mids if not _too_close(float(p["second"]), anchors)]
    return _cap_frames(anchors, extras)


def build_checklist(frames: list[dict]) -> dict:
    """Heuristic checklist from frame slots and vision problem text (no new model fields)."""
    by_slot: dict[str, list[dict]] = {}
    for frame in frames:
        slot = str(frame.get("slot") or "")
        if not slot and float(frame.get("second") or -1) == 0:
            slot = "cover"
        if not slot:
            slot = "sample"
        by_slot.setdefault(slot, []).append(frame)

    def slot_ok(slot: str, bad_fragments: tuple[str, ...]) -> bool:
        rows = by_slot.get(slot) or []
        if not rows:
            return True
        for row in rows:
            problem = str(row.get("problem") or "")
            if problem and problem != "没有问题" and any(part in problem for part in bad_fragments):
                return False
            if row.get("text_ok") is False and slot in ("cover", "hook"):
                return False
        return True

    joined = "；".join(
        str(row.get("problem") or "")
        for row in frames
        if row.get("problem") and row["problem"] != "没有问题"
    )
    subtitle_safe = not any(token in joined for token in ("字幕", "挡住主体", "挡脸", "压住"))
    return {
        "cover_readable": slot_ok("cover", ("黑", "空白", "裁", "糊", "看不清")),
        "hook_delivered": slot_ok("hook", ("没有出现", "不符", "空白")),
        "cta_visible": slot_ok("cta", ("没有出现", "不符", "空白")),
        "subtitle_safe": subtitle_safe,
    }


def _video_file(job) -> Path | None:
    raw = str(getattr(job, "video_path", "") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    if path.is_file():
        return path
    try:
        from src.utils.paths import resolve_data_path

        resolved = resolve_data_path(raw)
    except Exception:
        return None
    return resolved if resolved.is_file() else None


def grab_frame(video: Path, second: float, dest: Path) -> None:
    from src.utils.ffmpeg_bin import resolve_ffmpeg_exe

    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            resolve_ffmpeg_exe(),
            "-y",
            "-i",
            str(video),
            "-ss",
            f"{second:.3f}",
            "-frames:v",
            "1",
            "-q:v",
            "3",
            str(dest),
        ],
        check=True,
        capture_output=True,
    )


_VISION_SETUP_HINT = (
    "未配置视觉模型。请在「系统配置 → 模型配置」启用 vision 类型并填写 API Key；"
    "不要用 read_image（那是导演语言模型，无法看图）。"
)


def _resolve_frame_image(path: str) -> Path | None:
    raw = (path or "").strip().strip('"')
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_file():
        return candidate
    try:
        from src.utils.paths import resolve_data_path

        resolved = resolve_data_path(raw)
        if resolved.is_file():
            return resolved
    except Exception:
        pass
    return None


def look_review_frame(image_path: str, *, frame: dict | None = None) -> dict:
    """Analyze one review JPEG with the vision profile (not the director language model)."""
    image = _resolve_frame_image(image_path)
    if image is None:
        return {"ok": False, "note": f"找不到抽帧图片：{image_path}"}
    meta = dict(frame or {})
    try:
        seen = _look_with_vision(meta, image)
    except Exception as exc:
        return {"ok": False, "note": str(exc)[:240]}
    err = str(seen.get("vision_error") or "").strip()
    if err:
        return {"ok": False, "note": err}
    if not seen:
        return {"ok": False, "note": _VISION_SETUP_HINT}
    problem = str(seen.get("problem") or "").strip() or "没有问题"
    bits = [
        f"特效可见：{'是' if seen.get('effect_visible') else '否'}",
        f"文字可读：{'是' if seen.get('text_ok') else '否'}",
        f"结论：{problem}",
    ]
    return {
        "ok": True,
        "note": "；".join(bits),
        "effect_visible": bool(seen.get("effect_visible")),
        "text_ok": bool(seen.get("text_ok")),
        "problem": problem,
        "path": str(image),
    }


def _look_with_vision(frame: dict, image: Path) -> dict:
    from services.ingestion.image_score_vl import _encode_image_data_url, _load_json_payload
    from services.model_config.registry import get_vision_client
    from services.model_config.token_usage import complete_chat

    client, profile = get_vision_client()
    if client is None or not profile:
        return {"vision_error": _VISION_SETUP_HINT}
    expected = frame.get("headline") or frame.get("spoken") or ""
    prompt = (
        "这是一条已完成短片里的一帧，特效应该已经出现。"
        f"这一章叫「{frame.get('chapter') or '本章'}」，特效是「{frame.get('effect_label') or ''}」。"
        f"画面上预期出现的字：{expected or '没有额外大字'}。"
        f"这一章要让观众明白：{frame.get('copy') or frame.get('spoken') or ''}。"
        "只看这一帧，判断特效有没有出现、字有没有被裁掉或糊掉、配图和这一章是否明显不符、有没有大块空白、字幕有没有挡住主体。"
        '只返回 JSON：{"effect_visible":true,"text_ok":true,"problem":"没有问题"}。'
        "有问题就用一句中文写在 problem 里。"
    )
    content = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": _encode_image_data_url(image, max_edge_px=768)}},
    ]
    kwargs: dict[str, Any] = {
        "model": profile["model"],
        "messages": [{"role": "user", "content": content}],
        "max_tokens": 300,
        "temperature": 0.1,
        "timeout": int(profile.get("timeout") or 60),
    }
    if profile.get("json_mode", True):
        kwargs["response_format"] = {"type": "json_object"}
    try:
        response = complete_chat(client, kind="vision", profile=profile, task="frame_review", **kwargs)
    except Exception as first_exc:
        kwargs.pop("response_format", None)
        try:
            response = complete_chat(client, kind="vision", profile=profile, task="frame_review", **kwargs)
        except Exception as second_exc:
            return {"vision_error": str(second_exc)[:200] or str(first_exc)[:200]}
    raw = response.choices[0].message.content or ""
    data = _load_json_payload(raw) or {}
    if not isinstance(data, dict):
        return {"vision_error": "视觉模型返回无法解析，请检查模型配置或改用通义 VL / GPT-4o。"}
    return {
        "effect_visible": bool(data.get("effect_visible")),
        "text_ok": bool(data.get("text_ok")),
        "problem": str(data.get("problem") or "").strip()[:120],
    }


def review_frames(
    job,
    *,
    workspace: Path | None = None,
    grab: Callable[[Path, float, Path], None] | None = None,
    look: Callable[[dict, Path], dict] | None = None,
) -> dict:
    video = _video_file(job)
    if video is None:
        return {"ok": False, "note": "还没有成片。先出片，再抽帧看效果。", "frames": []}
    plan = _load(getattr(job, "plan_json", None))
    props = build_narrated_cut_props(job)
    points = choose_frames(plan, props)
    if not points:
        return {"ok": False, "note": "成片没有可看的镜头。", "frames": []}
    folder = (workspace or video.parent) / "reviews"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame-*.jpg"):
        old.unlink(missing_ok=True)
    grabber = grab or grab_frame
    viewer = look if look is not None else _look_with_vision
    frames: list[dict] = []
    for index, point in enumerate(points, start=1):
        dest = folder / f"frame-{index:02d}.jpg"
        try:
            grabber(video, float(point["second"]), dest)
        except Exception as exc:
            return {"ok": False, "note": f"抽帧没有完成：{exc}", "frames": frames}
        seen = {}
        try:
            seen = viewer(point, dest) or {}
        except Exception as exc:
            seen = {"vision_error": str(exc)[:200]}
        vision_err = str(seen.get("vision_error") or "").strip()
        problem = str(seen.get("problem") or "").strip()
        if vision_err and not problem:
            problem = f"视觉未分析：{vision_err}"
        frames.append({
            **point,
            "path": str(dest),
            "effect_visible": bool(seen.get("effect_visible")),
            "text_ok": bool(seen.get("text_ok")),
            "problem": problem,
            "vision_error": vision_err,
        })
    passes = int(plan.get("review_passes") or 0) + 1
    plan["review_passes"] = passes
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
    (folder / "index.json").write_text(json.dumps(frames, ensure_ascii=False, indent=2), encoding="utf-8")
    problems = [
        f"{row['chapter'] or row['line_id']}：{row['problem']}"
        for row in frames
        if row["problem"] and row["problem"] != "没有问题"
    ]
    if problems:
        found = "看到的问题：" + "；".join(problems) + "。"
    elif any(row["problem"] == "没有问题" for row in frames):
        found = "抽出的帧里没有看到要改的问题。"
    else:
        found = (
            "视觉模型没有分析这些帧（请先在「模型配置」启用 vision）。"
            "可对每张调用 premium_look_review_frame，传入 path；不要用 read_image。"
        )
    stop = ""
    if passes >= 3:
        stop = "这一轮已经抽过三遍。把还存在的问题告诉用户，不要再自动出片。"
    elif problems:
        stop = "有问题就改这一章的特效、大字或配图，再出片，然后再次抽帧。画面已经对上章节文案就停。"
    elif any(row["problem"] == "没有问题" for row in frames):
        stop = "画面已经对上，可以停。"
    else:
        stop = "看完这些帧再决定要不要改特效。"
    checklist = build_checklist(frames)
    checklist_bits = []
    if not checklist.get("cover_readable"):
        checklist_bits.append("封面帧可读性存疑")
    if not checklist.get("hook_delivered"):
        checklist_bits.append("开头 hook 未兑现")
    if not checklist.get("cta_visible"):
        checklist_bits.append("结尾 CTA 不明显")
    if not checklist.get("subtitle_safe"):
        checklist_bits.append("字幕可能挡主体")
    checklist_note = ""
    if checklist_bits:
        checklist_note = "审片清单：" + "；".join(checklist_bits) + "。"
    note = f"已抽出 {len(frames)} 帧。{checklist_note}{found}{stop}"
    slot_warning = share_line_warning(plan)
    if slot_warning:
        note = note + slot_warning
    return {
        "ok": True,
        "note": note,
        "frames": frames,
        "passes": passes,
        "checklist": checklist,
    }
