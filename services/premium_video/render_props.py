"""Props for the narrated composition. Output path is chosen by the caller."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from services.premium_video.channels_compliance import AI_DISCLOSURE
from services.premium_video.channels_plan import channels_target
from services.premium_video.cutaways import DIGITAL_PLAYBACK_RATE, render_issue
from services.premium_video.cutaway_assets import asset_path
from services.premium_video.jobs import NARRATION_GAP_SECONDS, loaded_article_text


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def build_narrated_cut_props(job) -> dict:
    return _with_cutaways(job, _speech_props(job))


def build_remake_props(job, *, preview=None) -> dict:
    """Both outputs use the same absolute frame clock and continuous speech track."""
    from services.premium_video.avatar import continuous_avatar_ready
    from services.premium_video.jobs import narration_matches_plan

    if not narration_matches_plan(job):
        raise RuntimeError("口播已变更，请重新配音")
    timeline = _load(job.timeline_json)
    if preview is None and not continuous_avatar_ready(job):
        raise RuntimeError("请先生成全片口型")
    track = preview or timeline["avatar"]
    props = _speech_props(job)
    props.update(composition="VideoRemake", width=1080, height=1920, fps=24,
                 preview=preview is not None, avatar_path=track["path"], narration_path=track["audio_path"],
                 narration_seconds=props["duration"], avatar_seconds=track.get("video_seconds", 0))
    for clip in props["clips"]:
        clip.pop("audio_path", None)
        clip.pop("avatar_path", None)
    return _with_cutaways(job, props)


def preferred_image_path(image: dict) -> str:
    clean = image.get("clean")
    if isinstance(clean, dict) and clean.get("status") == "cleaned" and clean.get("cleaned_path"):
        return str(clean["cleaned_path"])
    return str(image.get("local_path") or image.get("path") or "")


def _speech_props(job) -> dict:
    from services.premium_video.reference import VideoStyle, effective_style

    plan = _load(getattr(job, "plan_json", None))
    timeline = _load(getattr(job, "timeline_json", None))
    materials = _load(getattr(job, "materials_json", None))
    spoken = {row.get("id"): row for row in timeline.get("lines") or [] if isinstance(row, dict)}
    images = {row.get("id"): row for row in materials.get("images") or [] if isinstance(row, dict)}
    lines = [row for row in plan.get("lines") or [] if isinstance(row, dict)]
    from services.premium_video.effect_library import chapters_by_line

    chapter_of = chapters_by_line(plan)
    clips = []
    clean_notes = []
    cursor = 0.0
    for index, line in enumerate(lines):
        audio = spoken.get(line.get("id")) or {}
        duration = float(audio.get("duration") or 0)
        visual = dict(line.get("visual") or {})
        if visual.get("type") == "image":
            image = images.get(visual.get("image_id")) or {}
            clean = image.get("clean") if isinstance(image.get("clean"), dict) else {}
            status = clean.get("status")
            visual["path"] = preferred_image_path(image)
            if status in {"failed", "skipped"}:
                clean_notes.append({
                    "image_id": image.get("id") or visual.get("image_id"),
                    "status": status,
                    "reason": clean.get("reason") or "",
                })
        caption = str(line.get("text") or "")
        if visual.get("type") == "motion":
            from services.premium_video.motion_clip import motion_file

            visual["path"] = str(motion_file(str(getattr(job, "id", "") or ""), str(line.get("id") or "")))
            caption = ""
        if visual.get("type") == "card":
            caption = " ".join(part for part in (str(visual.get("text") or ""), str(visual.get("value") or "")) if part)
        words = []
        for word in audio.get("words") or []:
            if not isinstance(word, dict):
                continue
            words.append({
                "text": str(word.get("text") or ""),
                "start": float(word.get("start") or 0),
                "end": float(word.get("end") or 0),
            })
        chapter = chapter_of.get(str(line.get("id") or "")) or {}
        clips.append({
            "id": line.get("id"),
            "start": cursor,
            "duration": duration,
            "text": line.get("text") or "",
            "caption": caption,
            "animation": str(visual.get("animation") or ""),
            "transition_in": str(visual.get("transition_in") or ""),
            "look": str(visual.get("look") or ""),
            "hold": str(visual.get("hold") or ""),
            "shine": bool(visual.get("shine")),
            "number_pop": bool(visual.get("number_pop")),
            "words": words,
            "visual": visual,
            "effect": str(chapter.get("effect") or "image_entrance"),
            "effect_headline": str(chapter.get("headline") or ""),
            "effect_left": str(chapter.get("left") or ""),
            "effect_right": str(chapter.get("right") or ""),
            "audio_path": audio.get("audio_path") or "",
            "avatar_path": audio.get("avatar_path") or "",
            "avatar_start": float(audio.get("avatar_start") or 0),
        })
        cursor += duration
        if index < len(lines) - 1:
            cursor += NARRATION_GAP_SECONDS
    template = _template_frame(plan)
    style = effective_style(materials)
    return {
        "composition": "NarratedCut",
        **({"videoStyle": style} if style != VideoStyle().model_dump() else {}),
        "width": int((template.get("canvas") or {}).get("width") or 1080),
        "height": int((template.get("canvas") or {}).get("height") or 1920),
        "fps": int((template.get("canvas") or {}).get("fps") or 24),
        "duration": cursor,
        "title": str(plan.get("title") or ""),
        "captions": str(plan.get("captions") or "sentence"),
        "caption_plate": str(plan.get("caption_plate") or ""),
        "template": template,
        "clips": clips,
        "duck": {"db": -20, "fade": 0.2},
        "clean_notes": clean_notes,
        "aiDisclosure": AI_DISCLOSURE if channels_target(plan) else "",
    }


def build_digital_human_news_props(job) -> dict:
    """Build render props for the digital human news composition."""
    from services.premium_video.digital_news_motion import native_card_motion

    base = _speech_props(job)
    playback_rate = DIGITAL_PLAYBACK_RATE
    narration_seconds = float(base.get("duration") or 0)
    base["duration"] = math.ceil(
        narration_seconds / playback_rate * 24
    ) / 24
    plan = _load(getattr(job, "plan_json", None))
    materials = _load(getattr(job, "materials_json", None))
    timeline = _load(getattr(job, "timeline_json", None))
    avatar = timeline.get("avatar") if isinstance(timeline.get("avatar"), dict) else {}
    article_text = loaded_article_text(materials)
    article_sources = {
        str(row.get("id") or ""): {
            "title": str(row.get("title") or ""),
            "url": str(row.get("source_url") or ""),
        }
        for row in materials.get("articles") or []
        if isinstance(row, dict)
    }
    image_sources = {
        str(row.get("id") or ""): {
            "title": str(row.get("source_title") or row.get("title") or ""),
            "url": str(row.get("source_url") or ""),
        }
        for row in materials.get("images") or []
        if isinstance(row, dict)
    }
    lines = {
        str(row.get("id") or ""): row
        for row in plan.get("lines") or []
        if isinstance(row, dict)
    }
    clips = []
    for clip in base.get("clips") or []:
        line = lines.get(str(clip.get("id") or ""), {})
        visual = dict(clip.get("visual") or {})
        if visual.get("type") == "image":
            dimensions = _image_dimensions(str(visual.get("path") or ""))
            if dimensions:
                visual["source_width"], visual["source_height"] = dimensions
        source_id = str(line.get("source_article_id") or "")
        evidence_id = str(line.get("evidence_asset_id") or "")
        image_id = evidence_id or str(visual.get("image_id") or "")
        source = image_sources.get(image_id) or article_sources.get(source_id) or {}
        visual["source_label"] = source.get("title") or "来源稿"
        visual["source_url"] = source.get("url") or ""
        if visual.get("type") == "card" or (visual.get("type") == "image" and not evidence_id):
            visual["motion"] = native_card_motion(line, visual, article_text.get(source_id) or "")
        clip_start = float(clip.get("start") or 0)
        clip_duration = float(clip.get("duration") or 0)
        words = [
            {
                **word,
                "start": float(word.get("start") or 0) / playback_rate,
                "end": float(word.get("end") or 0) / playback_rate,
            }
            for word in clip.get("words") or []
            if isinstance(word, dict)
        ]
        clips.append({
            **clip,
            "start": clip_start / playback_rate,
            "duration": clip_duration / playback_rate,
            "words": words,
            "chapter": str(line.get("chapter") or ""),
            "kind": str(line.get("kind") or ""),
            "on_camera": bool(line.get("on_camera")),
            "caption": str(line.get("text") or ""),
            "visual": visual,
        })
    base.update({
        "composition": "DigitalHumanNews",
        "width": 1080,
        "height": 1920,
        "fps": 24,
        "titleLines": [
            str(value).strip()
            for value in plan.get("title_lines") or []
            if isinstance(value, str) and value.strip()
        ][:3],
        "series": str((plan.get("meta") or {}).get("series") or "AI 快讯") if isinstance(plan.get("meta"), dict) else "AI 快讯",
        "presenter": str((plan.get("meta") or {}).get("presenter") or "AINews 主播") if isinstance(plan.get("meta"), dict) else "AINews 主播",
        "clips": clips,
        "playbackRate": playback_rate,
        "avatar_path": str(avatar.get("path") or ""),
        "narration_path": str(avatar.get("audio_path") or ""),
        "avatar_seconds": float(avatar.get("video_seconds") or 0),
        "narration_seconds": narration_seconds,
    })
    _with_cutaways(job, base)
    bgm = plan.get("bgm") if isinstance(plan.get("bgm"), dict) else {}
    if not bgm:
        from services.premium_video.bgm import choose_digital_news_bgm

        bgm = choose_digital_news_bgm(job, plan, materials)
    bgm_path = ""
    bgm_asset = str(bgm.get("asset") or "")
    if bgm_asset and bgm.get("mode") != "off":
        from services.premium_video.bgm import is_safe_music_asset
        from src.utils.paths import resolve_local_asset_path

        if is_safe_music_asset(bgm_asset):
            resolved = resolve_local_asset_path(bgm_asset)
            if resolved is not None and resolved.is_file():
                bgm_path = str(resolved)
    from services.premium_video.audio_mix import build_bgm_volume_curve, news_bgm_base_volume

    base["bgm_path"] = bgm_path
    duration = base["duration"]
    if not bgm_path:
        end = max(1, round(duration * base["fps"]))
        base["bgm_volume_curve"] = {"frames": [0, end], "volumes": [0.0, 0.0]}
        return base
    energetic_mix = str(bgm.get("profile") or "").strip().lower() == "news_energetic"
    duck_db = -7.0 if energetic_mix else -6.0
    base_volume = 0.24
    if energetic_mix:
        base_volume = news_bgm_base_volume(
            base["narration_path"], bgm_path, duration=duration, duck_db=duck_db,
        )
    voice_clips = clips
    if base["narration_path"]:
        voice_clips = [{"start": 0, "duration": duration, "audio_path": base["narration_path"]}]
    base["bgm_volume_curve"] = build_bgm_volume_curve(
        voice_clips, duration=duration, fps=base["fps"], base_volume=base_volume, duck_db=duck_db,
    )
    return base


def _with_cutaways(job, props: dict) -> dict:
    """Allocate integer frames after playback speed is applied, leaving audio clips intact."""
    pack = _load(getattr(job, "materials_json", None))
    tracks = pack.get("cutaways")
    if not tracks:
        return props
    issue = render_issue(job)
    if issue:
        raise RuntimeError(issue)
    assets = {row["id"]: row for row in pack.get("cutaway_assets") or []}
    images = {row["id"]: row for row in pack.get("images") or [] if isinstance(row, dict) and row.get("id")}
    fps = props["fps"]
    # The composition rounds its final duration to the nearest frame in JS.
    output_frames = max(1, math.floor(props["duration"] * fps + .5))
    for i, clip in enumerate(props["clips"], 1):
        shots = (tracks.get(str(clip["id"])) or {}).get("shots")
        if not shots:
            continue
        remake = props["composition"] == "VideoRemake"
        if remake:
            # Let the final shot fill the pause. Round absolute cut points, never individual lengths.
            start = math.floor(clip["start"] * fps + .5)
            end = math.floor(props["clips"][i]["start"] * fps + .5) if i < len(props["clips"]) else output_frames
        else:
            start = math.ceil(clip["start"] * fps)
            end = min(output_frames, math.ceil((clip["start"] + clip["duration"]) * fps))
        if end - start < len(shots):
            raise RuntimeError(f"第 {i} 句时长太短，镜头过多，请减少镜头或延长配音")
        total = sum(shot["weight"] for shot in shots)
        cursor = start
        cumulative = 0.0
        clip["cutaways"] = []
        for index, shot in enumerate(shots, 1):
            cumulative += shot["weight"]
            boundary = start + round((end - start) * cumulative / total)
            boundary = min(end - (len(shots) - index), max(cursor + 1, boundary))
            visual = {"type": "base"}
            if shot["kind"] == "asset":
                asset = assets[shot["asset_id"]]
                visual = {"type": asset["kind"], "path": str(asset_path(str(job.id), asset))}
                if asset["kind"] == "video":
                    frames = max(1, round(asset["duration_sec"] * fps))
                    visual.update(source_frames=frames, trim_frames=min(frames - 1, round(shot.get("trim_sec", 0) * fps)))
            elif shot["kind"] == "image":
                image = images[shot["image_id"]]
                clean = image.get("clean") if isinstance(image.get("clean"), dict) else {}
                visual = {"type": "image", "image_id": image["id"],
                          "source_label": image.get("source_title") or image.get("title") or "",
                          "path": preferred_image_path(image)}
                if clean.get("status") in {"failed", "skipped"}:
                    props["clean_notes"].append({"image_id": image["id"], "status": clean["status"],
                                                 "reason": clean.get("reason") or ""})
            clip["cutaways"].append({"from_frame": cursor, "frames": boundary - cursor, "visual": visual})
            if remake:
                clip["cutaways"][-1].update(presenter=shot["presenter"], position=shot["position"])
            cursor = boundary
    return props


def _image_dimensions(path: str) -> tuple[int, int] | None:
    if not path:
        return None
    try:
        from PIL import Image

        with Image.open(path) as image:
            width, height = image.size
    except (OSError, ValueError):
        return None
    return (int(width), int(height)) if width > 0 and height > 0 else None


def _template_frame(plan: dict) -> dict:
    """Use the template named in the plan, otherwise the builtin flash-news portrait default."""
    from services.ingestion.render_templates import get_builtin_default_template_id, get_render_template
    from src.utils.config import Config

    wanted = str(plan.get("template_id") or "").strip()
    fallback_id = get_builtin_default_template_id()
    try:
        spec = get_render_template(wanted or fallback_id)
    except ValueError:
        spec = get_render_template(fallback_id)
    canvas = spec.get("canvas") if isinstance(spec.get("canvas"), dict) else {}
    typography = spec.get("typography") if isinstance(spec.get("typography"), dict) else {}
    background = ""
    relative = str(spec.get("background_image") or "").strip()
    if relative:
        candidate = Config.ROOT_DIR / relative
        if candidate.is_file():
            background = str(candidate)
    return {
        "id": str(spec.get("id") or ""),
        "background": background,
        "title_color": str(typography.get("main_line1_color") or "#FFFFFF"),
        "summary_size": int(typography.get("summary_font_size") or 44),
        "canvas": {
            "width": int(canvas.get("width") or 1080),
            "height": int(canvas.get("height") or 1920),
            "fps": int(canvas.get("fps") or 24),
        },
    }


def _npx_command() -> list[str]:
    from services.ingestion.remotion_render_service import resolve_npx_argv
    from src.utils.paths import get_data_dir

    argv = resolve_npx_argv()
    if not (len(argv) == 1 and argv[0] == "npx") and Path(argv[0]).is_file():
        return argv
    name = "npx.cmd" if os.name == "nt" else "npx"
    prepared = get_data_dir() / "runtime" / "node" / name
    if prepared.is_file():
        return [str(prepared)]
    found = shutil.which("npx.cmd") or shutil.which("npx")
    if not found:
        raise RuntimeError("没有找到出片所需的 Node。请先在程序里完成出片环境准备。")
    return [found]


def _project_dir(job_id: str | None = None) -> Path:
    if job_id:
        from services.premium_video.remotion_workspace import project_for_job

        custom = project_for_job(job_id)
        if custom is not None:
            return custom
    from services.ingestion.remotion_render_service import remotion_project_dir
    from src.utils.paths import get_data_dir

    project = remotion_project_dir()
    if (project / "package.json").is_file():
        return project
    prepared = get_data_dir() / "runtime" / "remotion-project"
    if (prepared / "package.json").is_file():
        return prepared
    raise RuntimeError("没有找到出片项目。请先在程序里完成出片环境准备。")


def _existing_media(path: str) -> str:
    from src.utils.paths import resolve_data_path

    raw = str(path or "").strip()
    if not raw:
        return ""
    direct = Path(raw)
    if direct.is_file():
        return str(direct)
    resolved = resolve_data_path(raw)
    if resolved.is_file():
        return str(resolved)
    return ""


def resolve_image_path(session, image_id: str, preferred: str) -> str:
    """Use the same processed file in the editor and renderer, with the article as fallback."""
    from src.db.models.ingestion import ArticleImage

    found = _existing_media(preferred)
    if found or not image_id or session is None:
        return found
    row = session.get(ArticleImage, image_id)
    return _existing_media(str(getattr(row, "local_path", "") or ""))


def attach_image_paths(session, props: dict) -> dict:
    """Materials omit local files. Fill them from the saved image when the file is still there."""
    needs_dimensions = props.get("composition") == "DigitalHumanNews"
    clips = [row for row in props.get("clips") or [] if isinstance(row, dict)]
    for clip in [*clips, *(shot for row in clips for shot in row.get("cutaways") or [])]:
        visual = clip.get("visual") if isinstance(clip, dict) else None
        if not isinstance(visual, dict) or visual.get("type") != "image":
            continue
        image_id = str(visual.get("image_id") or "")
        preferred = str(visual.get("path") or "")
        found = resolve_image_path(session, image_id, preferred)
        if found:
            visual["path"] = found
            if needs_dimensions and (not visual.get("source_width") or found != preferred):
                dimensions = _image_dimensions(found)
                if dimensions:
                    visual["source_width"], visual["source_height"] = dimensions
        elif needs_dimensions and "motion" in visual:
            # Unbound images have a native animation available. Evidence stays an image.
            clip["visual"] = {"type": "card", "motion": visual["motion"]}
    return props


def _stage_for_render(props: dict, project: Path, *, folder: Path | None = None) -> dict:
    staged = json.loads(json.dumps(props))
    for i, clip in enumerate(staged.get("clips") or [], 1):
        if not isinstance(clip, dict):
            continue
        for j, shot in enumerate(clip.get("cutaways") or [], 1):
            visual = shot["visual"]
            if visual["type"] != "base" and not Path(visual.get("path") or "").is_file():
                raise RuntimeError(f"第 {i} 句 · 镜头 {j} 素材文件丢失，请替换或重新上传")
    public = project / "public"
    folder = folder or public / "runtime" / "premium" / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=True)
    counter = 0
    staged_paths: dict[str, str] = {}

    def place(raw: str) -> str:
        nonlocal counter
        source = Path(str(raw))
        if not source.is_file():
            return str(raw)
        source_key = str(source.resolve())
        existing = staged_paths.get(source_key)
        if existing:
            return existing
        counter += 1
        target = folder / f"{counter:02d}{source.suffix.lower()}"
        shutil.copyfile(source, target)
        relative_path = target.relative_to(public).as_posix()
        staged_paths[source_key] = relative_path
        return relative_path

    for key in ("avatar_path", "narration_path", "bgm_path"):
        if staged.get(key):
            staged[key] = place(str(staged[key]))
    for clip in staged.get("clips") or []:
        if not isinstance(clip, dict):
            continue
        if clip.get("audio_path") and not staged.get("narration_path"):
            clip["audio_path"] = place(str(clip["audio_path"]))
        if clip.get("avatar_path") and not staged.get("avatar_path"):
            clip["avatar_path"] = place(str(clip["avatar_path"]))
        for item in [clip, *(clip.get("cutaways") or [])]:
            visual = item.get("visual")
            if isinstance(visual, dict) and visual.get("path"):
                visual["path"] = place(str(visual["path"]))
    template = staged.get("template")
    if isinstance(template, dict) and template.get("background"):
        template["background"] = place(str(template["background"]))
    return staged


@contextmanager
def _staged_props(props: dict, project: Path):
    """Keep this render's media available only while the CLI is running."""
    root = project / "public" / "runtime" / "premium"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as media, tempfile.TemporaryDirectory() as config:
        staged = _stage_for_render(props, project, folder=Path(media))
        path = Path(config) / "props.json"
        path.write_text(json.dumps(staged, ensure_ascii=False), encoding="utf-8")
        yield path


_BROWSER_LAUNCH_TIMEOUT = "timeout: 180000,"
_BROWSER_LAUNCH_TIMEOUT_STOCK = "timeout: 25000,"
_REMOTION_PROGRESS = re.compile(
    r"^(Rendered\s+\d+/\d+|.*\btime remaining\b.*|Bundling\s+\d+%|Downloading\b|Getting compositions\b|Composition\b)",
    re.I,
)
_REMOTION_RENDERED = re.compile(r"Rendered\s+(\d+)/(\d+)")


def _last_render_progress(text: str) -> tuple[int, int] | None:
    last: tuple[int, int] | None = None
    for line in text.splitlines():
        match = _REMOTION_RENDERED.search(line)
        if match:
            last = (int(match.group(1)), int(match.group(2)))
    return last


def _is_remotion_progress_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    return bool(_REMOTION_PROGRESS.match(stripped))


def _relax_browser_launch(project: Path) -> None:
    """The renderer opens the browser while the first bundle is still running.

    That launch gives up after 25 seconds. A cold bundle holds the process
    longer than that, so the browser is reported as timed out while bundling
    is still at a few percent. The browser itself starts; it just is not
    given long enough.
    """
    script = project / "node_modules" / "@remotion" / "renderer" / "dist" / "open-browser.js"
    if not script.is_file():
        return
    source = script.read_text(encoding="utf-8")
    if _BROWSER_LAUNCH_TIMEOUT in source or _BROWSER_LAUNCH_TIMEOUT_STOCK not in source:
        return
    script.write_text(source.replace(_BROWSER_LAUNCH_TIMEOUT_STOCK, _BROWSER_LAUNCH_TIMEOUT, 1), encoding="utf-8")


def _save_render_log(text: str, job_id: str | None) -> str:
    if not job_id:
        return ""
    from src.utils.paths import get_data_dir

    log_dir = get_data_dir() / "premium-videos" / str(job_id)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "last-render.log"
    log_path.write_text(text, encoding="utf-8", errors="replace")
    return f"data/premium-videos/{job_id}/last-render.log"


def _render_failure(stderr: str, stdout: str, *, job_id: str | None = None) -> str:
    text = f"{stderr or ''}\n{stdout or ''}"
    log_ref = _save_render_log(text, job_id)
    if "BrowserRunner.js" in text and "Timeout.onTimeout" in text:
        return "出片失败：无头浏览器在打包还没完成时超时了。再出一次片即可。"
    skip = re.compile(
        r"node_modules|\.min\.js:\d+\)|^\s*at [A-Za-z]{1,2} \(|scheduler\.production",
        re.I,
    )
    candidates: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or skip.search(stripped) or _is_remotion_progress_line(stripped):
            continue
        if re.match(r"^(Error|TypeError|ReferenceError|RangeError|SyntaxError)\b", stripped):
            candidates.append(stripped[:400])
        lower = stripped.lower()
        if "above error occurred" in lower or "check the render" in lower:
            candidates.append(stripped[:400])
        if "composition" in lower and ("not found" in lower or "was not found" in lower):
            candidates.append(stripped[:400])
        if stripped.startswith("出片失败：") or stripped.startswith("Error:"):
            candidates.append(stripped[:400])
        if re.search(r"(target closed|page crashed|out of memory|enospc|ENOMEM|sigkill|killed|ffmpeg|invalid data|could not open)",
                     stripped, re.I):
            candidates.append(stripped[:400])
    if candidates:
        raw = candidates[-1].removeprefix("出片失败：").removeprefix("Error:").strip()
        m = re.search(r"Minified React error #(\d+)", raw)
        if m:
            code = m.group(1)
            hints = {
                "31": "传给组件的不是合法 React 子节点（常见：某字段应是字符串却传了对象）。",
                "130": "元素类型无效（import 或 composition 名写错）。",
            }
            extra = hints.get(code, "请对照 data/.../last-render.log 检查最近改的镜头或小动画。")
            suffix = f"log：{log_ref}" if log_ref else ""
            return f"出片失败：React 渲染错误 #{code}。{extra}" + (f" {suffix}" if suffix else "")
        return f"出片失败：{raw}"
    if re.search(r"react-dom.*production\.min\.js|Minified React error", text, re.I):
        msg = (
            "出片失败：Remotion 里 React 组件渲染崩溃。"
            "常见原因：某一镜 visual、小动画或章节特效参数不合法，或配图/配音路径失效。"
            "可改 plan 后去掉最近加的小动画或特效再 render；需要时先 review_frames。"
        )
        if log_ref:
            msg += f" 完整日志：{log_ref}"
        return msg
    for line in reversed(text.splitlines()):
        stripped = line.strip()
        if stripped.startswith("Error:") and "node_modules" not in stripped:
            return f"出片失败：{stripped.removeprefix('Error:').strip()}"
    progress = _last_render_progress(text)
    if progress and progress[0] < progress[1]:
        current, total = progress
        msg = (
            f"出片失败：Remotion 在第 {current}/{total} 帧附近中断（进程退出），"
            "常见原因是无头浏览器崩溃、内存不足，或某一镜的配图/小动画/动效视频异常。"
            "可先 review_frames 定位时间点，或暂时去掉 motion 镜头与小动画后再 render。"
        )
        if log_ref:
            msg += f" 完整日志：{log_ref}"
        return msg
    tail = " ".join(
        part.strip()
        for part in text.splitlines()
        if part.strip() and not skip.search(part) and not _is_remotion_progress_line(part)
    )
    if tail and "node_modules" not in tail[-300:]:
        return f"出片失败：{tail[-240:]}"
    msg = "出片失败：Remotion 渲染未成功，请查看本任务目录下的 last-render.log。"
    if log_ref:
        msg += f"（{log_ref}）"
    return msg


def render_narrated_cut(
    props: dict,
    output_path,
    *,
    job_id: str | None = None,
    composition: str | None = None,
    project_dir: Path | None = None,
) -> None:
    missing = [
        clip.get("audio_path")
        for clip in props.get("clips") or []
        if isinstance(clip, dict) and clip.get("audio_path") and not Path(str(clip["audio_path"])).is_file()
    ]
    if missing and not props.get("narration_path"):
        raise RuntimeError("配音文件已经不在了，需要先重新生成配音。")
    project = project_dir or _project_dir(job_id)
    comp_name = str(composition or props.get("composition") or "NarratedCut")
    from services.premium_video.remotion_workspace import (
        sync_digital_human_news_sources,
        sync_narrated_sources,
    )

    if comp_name == "DigitalHumanNews":
        sync_digital_human_news_sources(project)
    if comp_name == "VideoRemake":
        from services.premium_video.remotion_workspace import sync_remake_sources
        sync_remake_sources(project)
    sync_narrated_sources(project)
    if props.get("videoStyle") and comp_name in {"NarratedCut", "DigitalHumanNews"}:
        components = project / "src" / "compositions"
        target = components / f"{comp_name}.tsx"
        if (not target.is_file() or "videoStyle" not in target.read_text("utf-8")
                or not (components / "VideoStyle.tsx").is_file()):
            raise RuntimeError("当前出片工程不支持视频样式，请更新工程或恢复默认样式。")
    if comp_name in {"NarratedCut", "DigitalHumanNews"} and any(
        isinstance(c, dict) and c.get("cutaways") for c in props.get("clips") or []
    ):
        components = project / "src" / "compositions"
        target = components / f"{comp_name}.tsx"
        if (not target.is_file() or "<CutawayLayer" not in target.read_text("utf-8")
                or not (components / "CutawayLayer.tsx").is_file()):
            raise RuntimeError("当前出片工程不支持逐句混剪，请更新工程或恢复主画面。")
    _relax_browser_launch(project)
    from services.premium_video.remotion_workspace import remotion_cli_argv

    cli = remotion_cli_argv(project)
    env = os.environ.copy()
    env["PATH"] = str(Path(cli[0]).parent) + os.pathsep + env.get("PATH", "")
    env.setdefault(
        "REMOTION_CHROME_ARGS",
        "--no-sandbox --disable-setuid-sandbox --disable-dev-shm-usage",
    )
    with _staged_props(props, project) as props_path:
        result = subprocess.run(
            [
                *cli,
                "render",
                "src/index.ts",
                comp_name,
                str(output_path),
                f"--props={props_path}",
                "--codec=h264",
                *([f"--scale={1 / 3}", "--crf=27"] if comp_name == "VideoRemake" and props.get("preview") else []),
            ],
            cwd=str(project),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    if result.returncode != 0:
        raise RuntimeError(_render_failure(result.stderr, result.stdout, job_id=job_id))
