"""Skills the premium director chooses. Chat wording does not select them."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from services.knowledge_graph.related import related_stories
from services.premium_video.materials import RELATED_CHAR_CAP, open_article
from src.db.models.ingestion import IngestedArticle, Story
from src.db.models.premium_video import PremiumVideoJob

CATALOG = """你是导演，对话像 Cursor Agent：先写 drafts/reply.txt 给用户看，再决定要不要动计划或技能。
写口播、多平台文案、封面或发布前，先读 skills/content_studio_playbook.md（调研→角度→剧本→文案→标题/封面→出片）。
用户消息里若有「内容工作室」段落，按它指定的下一步技能执行（一次只交一个平台文案）；落盘后程序自动做人性化、标题建议、封面 brief 与发布文案同步。
不确定下一步时调用 studio_suggest（工具 premium_studio_suggest）：只返回建议列表，不自动 enqueue；按返回的 next.tool 自行调用。
根据用户这一轮的话，自己决定要调用哪些技能，以及要不要改 plan。不要靠用户的原句去对固定说法。
把技能决定写到 drafts/actions.json，格式是 {"actions": [{"skill": "技能名"}]}。可以按顺序写多个。某步返回「技能没有完成」时后面的动作不要继续（尤其 narrate、render）。用户没要求的事不要调用；打招呼、闲聊、问「有什么技能」时写 {"actions": []}。
要改口播、镜头、出镜或配图时，改 drafts/plan.json，并同时在 drafts/reply.txt 说明改了什么（配图几张、字数等）。纯聊天时不要动 plan.json。
用户要求重新做计划、多配图、每句不超过 N 字时：必须改 plan 且写 reply，不要只改文件不说话。
写计划或重选路线前读 skills/production_routes.md。在 plan.meta 里写 route（talking_news 默认、explainer_light、stock_story）和一句 route_reason。声画分工读 visual_ownership.md；改计划后读 plan_invalidation.md 决定要不要 narrate、avatar、render；片头 hook 读 cover_hook.md；用户长期偏好读 feedback_evolution.md 并写入 skills/user/。
目标平台是视频号时，把 plan.meta.platform 写成 wechat_channels，并先读 skills/channels_playbook.md。按它写 angle、template、share_line、forward_reason、comment_question 和 cover_text。口播结尾用转发理由，不要说关注本号。

open_article：装入同题索引里的一篇正文。参数 article_id。
open_related：装入一个相关主题的正文。参数 story_id。
find_related：按图谱节点再找相关主题。参数 node_id。
exclude_related：相关主题退出事实核对。
describe_images：为还没有说明的配图补说明。选图之前，如果说明是空的，先调用它。
search_images：从配图素材库按画面描述检索。参数 query，可选 limit（1 到 12）。库里有几万张已评估的图。返回的 image_id 才能写进计划，reason 要依据返回的画面说明。选图时已经做过水印检测，结果在 watermark。检索成功后程序会把 image_id 写入 plan.provenance.images（软门）；也可在 plan 里手写 provenance。
remove_watermark：去掉一张配图上的水印。参数 image_id。只对 watermark 为 true 的图调用。去掉之后出片用干净的那张，原图保留。
select_playbook：从打法库为这篇素材选最合适的打法。写口播计划之前，如果计划里还没有打法，先调用它。可选 name，用户点名某条打法时传入，不再重新排序。选中的打法只约束口播句子，不改资讯库文案、标题和标签。打招呼和闲聊不要调用。
select_effects：从特效库为每一章选一个特效。连续几句是一章。先写 copy（章节文案，大约 80 到 160 字，按文章写清事实、判断和画面），再按这段文案选特效和画面，不要只凭口播句子。参数 chapters，每项含 copy、title、line_ids、effect、reason，节拍大字和杂志分栏再写 headline，纸面对照再写 left 和 right。可选 name，用户点名时每一章都用这一种。目录见 skills/effect_library.md。没有合适的用 image_entrance。打招呼和闲聊不要调用。
review_frames：成片完成后抽帧检查画面和特效。没有参数。看返回的 problem 与 checklist（封面/hook/CTA/字幕），有问题就改这一章的特效或画面，再出片，然后再次调用。画面已经对上就停。同一轮自动改两遍；工具说已经抽过三遍时告诉用户，不要再自动出片。还没有成片、打招呼和闲聊不要调用。做法见 skills/frame_review.md。
look_review_frame：用**视觉模型**看一张抽帧 JPEG。参数 path（review_frames 返回的 path）。不要用 read_image（导演语言模型不能看图）。
write_copy：按 skills/viral_writer.md 留下公众号长文、小红书笔记、视频号口播和生图提示词。公众号卡兹克风见 skills/khazix_wechat.md（wechat.style=khazix）。写口播之前分四次交稿，每次只传一个平台或一份生图提示词；四次凑齐后落盘，程序做人性化与标题/封面 brief。channels 含 hook、segments、cta，每段分开写 visual 和 dialogue。image_prompts 里至少一条 ratio 为 9:16。事实、金额和极限说法必须来自已装入的文章。不改资讯库文案。打招呼和闲聊不要调用。
export_podcast：只要音频包、不要视频时调用。参数 title 可选。需先 narrate。产物在 premium-videos/{job}/podcast/。不创建发布任务。用户没要求播客时不要调用。
studio_suggest：只读。返回内容工作室阶段、建议技能序列与 next 一步（对应 premium_studio_suggest）。不写 plan、不排队、不执行。写口播与多平台文案前或路线卡住时可调用。可选 user_intent 复述用户本轮意图。
insert_motion：给一句口播嵌 3 到 8 秒竖屏小动画。参数 line_id、kind、duration，可选 provider（普通口播默认 huashu，数字人口播默认 remotion）。kind 可为 number、chart、mechanism、compare、timeline、quote、list。数字必须来自已装入文章。数字人口播的无图数据卡自带 Remotion 动效，可用本技能为非证据镜头补充机制或对比，主播继续同屏。打招呼和闲聊不要调用。见 skills/motion_clip.md。
narrate：按当前计划生成配音。
avatar：数字人口播用已试听通过的头像方案生成一条覆盖全片的口型轨道。普通口播按出镜句生成。
render：使用当前计划的配音出片。数字人口播走 DigitalHumanNews，缺少连续口型时会先做 avatar。普通口播默认走 NarratedCut，有出镜句时先做 avatar。普通口播可用 plan.render.composition 和 props_path 指定自定义 Composition 和工程内的 props 文件，或用 template_id 选择内置画面。
create_publish：把当前成片放进发布队列。参数 title，可选 description、tags、account_id、platform、scheduled_at。platform 可以是平台 id 或中文名。scheduled_at 是北京时间，格式 YYYY-MM-DDTHH:MM:SS；不写就尽快发布。用户没要求发布时不要调用。成片还没有时不要调用。发布前看任务 qa_json：releaseReady 为 false 时须在 reply 列出 warnings，除非用户仍明确要求发布。
studio：在本任务可写的出片工程里启动 Studio 预览（参数 composition 可选）。返回本地预览地址。
remotion_add：在出片工程里安装官方扩展包，actions 里写 package，例如 @remotion/transitions。装好后可改 Composition 并写入 plan.render。转场、质感、逐词字幕、数字弹出不要靠这个技能，用下面的特效技能。
set_transition：句与句的转场。参数 style：fade、slide、wipe、none。可选 line_id，不写就每一句都写上。
set_look：只给配图加质感。参数 style：vignette、glow、grain、none。可选 line_id。数据卡和字幕不加。
set_hold：入场之后的缓慢运动。参数 style：still、push_in、drift_up。可选 line_id。
set_shine：配图上扫一道光。参数 enabled，默认 true。可选 line_id，不写就只给配图句。
pop_number：数据卡上的数字弹入。参数 enabled，默认 true。可选 line_id，不写就只给数据卡。
set_captions：全片字幕。参数 mode：sentence、words、off。words 用配音里的词时间高亮；off 用于梗图，避免和画面上的字叠在一起。
set_caption_plate：字幕底衬。参数 style：none、bar。
set_template：背景模板。参数 template_id，必须是程序里已有的模板 id，例如 flash_news_violet、chronicle_archive_tech_blue。
用户说画面太平、要特效时，可以按句子调用这些技能。技能不够时先读 skills/motion_markup.md、skills/caption_pages.md 和 skills/docs_lookup.md，再改 video-project/src。技能只是快捷方式，不是上限。配音不用重做。
skills/user/ 里是用户自己添加的技能，先读再遵守。
导演可在 workspace/video-project 下改 Composition、装包、用 Studio 预览；详见 skills/visual_effects.md 与 skills/agent_video.md。
"""

_MATERIAL = {"open_article", "open_related", "find_related", "exclude_related", "search_images", "remove_watermark"}
_PRODUCTION = {"describe_images", "narrate", "avatar", "render", "studio", "remotion_add", "export_podcast"}
_EFFECTS = {
    "set_transition",
    "set_look",
    "set_hold",
    "set_shine",
    "pop_number",
    "set_captions",
    "set_caption_plate",
    "set_template",
}
_TRANSITIONS = {"fade", "slide", "wipe", "none"}
_LOOKS = {"vignette", "glow", "grain", "none"}
_HOLDS = {"still", "push_in", "drift_up"}
_CAPTIONS = {"sentence", "words", "off"}
_PLATES = {"none", "bar"}

PLAN_SKILLS = _EFFECTS | {
    "open_article", "open_related", "find_related", "exclude_related", "search_images",
    "select_playbook", "select_effects",
}

SKILL_LABEL = {
    "open_article": "打开文章",
    "open_related": "打开相关主题",
    "find_related": "再找相关主题",
    "exclude_related": "排除相关主题",
    "describe_images": "配图说明",
    "search_images": "检索素材库",
    "remove_watermark": "去掉水印",
    "select_playbook": "选择打法",
    "select_effects": "选择特效",
    "review_frames": "抽帧检查",
    "look_review_frame": "视觉看抽帧",
    "write_copy": "写多平台文案",
    "insert_motion": "嵌小动画",
    "narrate": "配音",
    "avatar": "数字人",
    "render": "出片",
    "create_publish": "创建发布任务",
    "export_podcast": "导出播客包",
    "studio": "预览",
    "remotion_add": "安装扩展",
    "set_transition": "转场",
    "set_look": "画面质感",
    "set_hold": "镜头缓动",
    "set_shine": "扫光",
    "pop_number": "数字弹出",
    "set_captions": "字幕样式",
    "set_caption_plate": "字幕底衬",
    "set_template": "背景模板",
}

SKILL_RUNNING = {
    "open_article": "正在装入正文",
    "open_related": "正在装入相关主题",
    "find_related": "正在查找相关主题",
    "exclude_related": "正在让相关主题退出核对",
    "describe_images": "正在为配图补说明",
    "search_images": "正在检索素材库",
    "remove_watermark": "正在去掉水印",
    "select_playbook": "正在选择打法",
    "select_effects": "正在选择特效",
    "review_frames": "正在抽帧看效果",
    "look_review_frame": "正在用视觉模型看抽帧",
    "write_copy": "正在写多平台文案",
    "insert_motion": "正在做小动画",
    "narrate": "正在生成配音",
    "avatar": "正在做出镜",
    "render": "正在做出成片",
    "create_publish": "正在创建发布任务",
    "export_podcast": "正在导出播客包",
    "studio": "正在打开预览",
    "remotion_add": "正在安装扩展包",
    "set_transition": "正在设置转场",
    "set_look": "正在设置画面质感",
    "set_hold": "正在设置镜头缓动",
    "set_shine": "正在设置扫光",
    "pop_number": "正在设置数字弹出",
    "set_captions": "正在设置字幕",
    "set_caption_plate": "正在设置字幕底衬",
    "set_template": "正在切换背景模板",
}


def _plan_lines(plan: dict) -> list[dict]:
    return [line for line in plan.get("lines") or [] if isinstance(line, dict)]


def _visual_of(line: dict) -> dict:
    visual = line.get("visual")
    if not isinstance(visual, dict):
        visual = {}
        line["visual"] = visual
    return visual


def _chosen_lines(plan: dict, action: dict, kinds: set[str] | None = None) -> tuple[list[dict], str]:
    lines = _plan_lines(plan)
    wanted = str(action.get("line_id") or "").strip()
    if wanted:
        matched = [line for line in lines if str(line.get("id") or "") == wanted]
        if not matched:
            return [], f"没有找到句子 {wanted}"
        return matched, ""
    if kinds is not None:
        matched = [line for line in lines if _visual_of(line).get("type") in kinds]
        return matched, ""
    return lines, ""


def apply_effect_actions(job, actions: list[dict]) -> list[str]:
    plan = _load(job.plan_json)
    notes: list[str] = []
    changed = False
    for action in actions:
        skill = str(action.get("skill") or "")
        if skill not in _EFFECTS:
            continue
        note, did = _apply_one_effect(plan, action)
        notes.append(note)
        changed = changed or did
    if changed:
        from services.premium_video.jobs import update_plan

        update_plan(job, plan)
    return notes


def _apply_one_effect(plan: dict, action: dict) -> tuple[str, bool]:
    skill = str(action.get("skill") or "")
    if skill == "set_captions":
        mode = str(action.get("mode") or "").strip()
        if mode not in _CAPTIONS:
            return "字幕只能是 sentence、words 或 off", False
        plan["captions"] = mode
        return f"字幕已改为 {mode}", True
    if skill == "set_caption_plate":
        style = str(action.get("style") or "").strip()
        if style not in _PLATES:
            return "字幕底衬只能是 none 或 bar", False
        plan["caption_plate"] = style
        return f"字幕底衬已改为 {style}", True
    if skill == "set_template":
        template_id = str(action.get("template_id") or "").strip()
        from services.ingestion.render_templates import get_render_template

        try:
            spec = get_render_template(template_id)
        except ValueError:
            return f"没有这个背景模板：{template_id}", False
        plan["template_id"] = str(spec.get("id") or template_id)
        return f"背景已换成 {spec.get('label') or plan['template_id']}", True
    if skill == "set_transition":
        style = str(action.get("style") or "").strip()
        if style not in _TRANSITIONS:
            return "转场只能是 fade、slide、wipe 或 none", False
        lines, missing = _chosen_lines(plan, action)
        if missing:
            return missing, False
        for line in lines:
            _visual_of(line)["transition_in"] = style
        return f"转场已设为 {style}", bool(lines)
    if skill == "set_look":
        style = str(action.get("style") or "").strip()
        if style not in _LOOKS:
            return "质感只能是 vignette、glow、grain 或 none", False
        lines, missing = _chosen_lines(plan, action, {"image"})
        if missing:
            return missing, False
        written = 0
        for line in lines:
            if _visual_of(line).get("type") != "image":
                continue
            _visual_of(line)["look"] = style
            written += 1
        if not written:
            return "这一句不是配图，不加质感", False
        return f"配图质感已设为 {style}", True
    if skill == "set_hold":
        style = str(action.get("style") or "").strip()
        if style not in _HOLDS:
            return "缓动只能是 still、push_in 或 drift_up", False
        lines, missing = _chosen_lines(plan, action)
        if missing:
            return missing, False
        for line in lines:
            _visual_of(line)["hold"] = style
        return f"镜头缓动已设为 {style}", bool(lines)
    if skill == "set_shine":
        enabled = bool(action.get("enabled", True))
        lines, missing = _chosen_lines(plan, action, {"image"})
        if missing:
            return missing, False
        written = 0
        for line in lines:
            if _visual_of(line).get("type") != "image":
                continue
            _visual_of(line)["shine"] = enabled
            written += 1
        if not written:
            return "这一句不是配图，不加扫光", False
        return "配图扫光已打开" if enabled else "配图扫光已关闭", True
    if skill == "pop_number":
        enabled = bool(action.get("enabled", True))
        lines, missing = _chosen_lines(plan, action, {"card"})
        if missing:
            return missing, False
        written = 0
        for line in lines:
            if _visual_of(line).get("type") != "card":
                continue
            _visual_of(line)["number_pop"] = enabled
            written += 1
        if not written:
            return "这一句不是数据卡，数字不会弹出", False
        return "数据卡数字会弹出" if enabled else "数据卡数字保持静止", True
    return "没有这个特效", False


def parse_actions(workspace: Path) -> list[dict]:
    path = workspace / "drafts" / "actions.json"
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return [{"skill": "", "error": "技能清单不是合法 JSON"}]
    rows = payload.get("actions") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return [{"skill": "", "error": "技能清单不是列表"}]
    actions = []
    for row in rows:
        if isinstance(row, dict) and row.get("skill"):
            actions.append(row)
    return actions


def apply_material_actions(session: Session, pack: dict, actions: list[dict]) -> tuple[list[str], dict]:
    notes: list[str] = []
    for action in actions:
        skill = str(action.get("skill") or "")
        if skill not in _MATERIAL:
            continue
        if skill == "open_article":
            article_id = str(action.get("article_id") or "")
            try:
                pack = open_article(pack, article_id)
            except ValueError as exc:
                notes.append(str(exc))
                continue
            target = next((row for row in pack.get("articles") or [] if row.get("id") == article_id), {})
            notes.append(target.get("open_error") or f"已装入文章 {article_id}")
        elif skill == "open_related":
            notes.append(_open_related_story(session, pack, str(action.get("story_id") or "")))
        elif skill == "find_related":
            notes.append(_append_node(session, pack, str(action.get("node_id") or "")))
        elif skill == "exclude_related":
            pack["related_excluded"] = True
            notes.append("相关主题已退出事实校验")
        elif skill == "search_images":
            from services.premium_video.image_library import search_and_attach

            _hits, note = search_and_attach(
                session,
                pack,
                str(action.get("query") or ""),
                limit=int(action.get("limit") or 8),
                job_id=str(action.get("job_id") or ""),
            )
            notes.append(note)
        elif skill == "remove_watermark":
            from services.premium_video.image_library import _publish_image_index
            from services.premium_video.watermark import remove_watermark

            try:
                note = remove_watermark(session, pack, str(action.get("image_id") or ""))
            except ValueError as exc:
                notes.append(f"技能没有完成：{exc}")
                continue
            _publish_image_index(pack, str(action.get("job_id") or ""))
            if note.startswith("去水印没有") or "没装好" in note:
                notes.append(f"技能没有完成：{note}")
            else:
                notes.append(note)
    return notes, pack


def production_requests(actions: list[dict]) -> list[dict]:
    return [action for action in actions if str(action.get("skill") or "") in _PRODUCTION and not action.get("error")]


def run_production(session: Session, job: PremiumVideoJob, actions: list[dict]) -> list[str]:
    from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE

    notes: list[str] = []
    plan = _load(job.plan_json)
    digital_news = plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE
    on_camera = digital_news or any(isinstance(line, dict) and line.get("on_camera") for line in plan.get("lines") or [])
    for action in actions:
        skill = str(action.get("skill") or "")
        if skill == "narrate":
            from services.premium_video.plan_readiness import narrate_block_reason

            block = narrate_block_reason(plan)
            if block:
                notes.append(f"技能没有完成：{block}")
                continue
            if job.stage == "plan":
                job.stage = "narration"
            _call("narration", "apply_narration", session, job)
            if job.error:
                notes.append(f"技能没有完成：{job.error}")
            else:
                from services.premium_video.jobs import narration_total_sec

                lines = _load(job.timeline_json).get("lines") or []
                total = narration_total_sec([
                    float(line.get("duration") or 0)
                    for line in lines
                    if isinstance(line, dict)
                ])
                if total <= 0:
                    job.error = "配音时长为 0 秒"
                    notes.append("技能没有完成：配音时长为 0 秒，请检查口播句子。")
                else:
                    notes.append(f"配音已生成，一共 {int(round(total))} 秒。")
        elif skill == "avatar":
            if not on_camera:
                notes.append("这一版没有出镜句，不做数字人")
                continue
            _call("avatar", "apply_avatar", session, job)
            job.stage = "avatar"
            notes.append(f"技能没有完成：{job.error}" if job.error else "已做出镜")
        elif skill == "studio":
            from services.premium_video.remotion_studio import start_studio
            from services.premium_video.remotion_workspace import ensure_job_remotion

            project = ensure_job_remotion(str(job.id))
            url = start_studio(str(job.id), project)
            notes.append(f"预览地址：{url}")
        elif skill == "remotion_add":
            from services.premium_video.remotion_studio import add_package
            from services.premium_video.remotion_workspace import ensure_job_remotion

            project = ensure_job_remotion(str(job.id))
            package = str(action.get("package") or action.get("package_name") or "")
            notes.append(add_package(project, package))
        elif skill == "render":
            from services.premium_video.jobs import narration_matches_plan
            from services.premium_video.plan_readiness import render_block_reason

            block = render_block_reason(job, plan)
            if block:
                notes.append(f"技能没有完成：{block}")
                continue
            if not narration_matches_plan(job):
                notes.append("技能没有完成：配音还没按当前计划生成，先生成配音")
                continue
            if on_camera and not _avatar_ready(job, plan):
                if not digital_news:
                    notes.append("出镜句还没有数字人")
                    continue
                _call("avatar", "apply_avatar", session, job)
                if job.error or not _avatar_ready(job, plan):
                    notes.append(f"技能没有完成：{job.error or '全片数字人口型还没有生成。'}")
                    continue
            job.stage = "render"
            job.error = ""
            try:
                _call("qa", "apply_render", session, job)
            except (RuntimeError, OSError) as exc:
                job.error = str(exc)
                notes.append(f"技能没有完成：{exc}")
                continue
            filmed = (job.video_path or "").strip()
            if job.error:
                detail = job.error
                if not detail.startswith("技能没有完成"):
                    detail = f"技能没有完成：{detail}"
                notes.append(detail)
            elif filmed:
                notes.append(f"已按当前配音出片。成片文件：{filmed}")
            else:
                notes.append("已按当前配音出片")
        elif skill == "export_podcast":
            from services.premium_video.podcast_export import export_podcast

            result = export_podcast(session, job, action)
            if result.get("ok"):
                notes.append(str(result.get("note") or "播客包已导出"))
            else:
                notes.append(str(result.get("note") or "播客包导出失败"))
    return notes


def _call(module_name: str, attr: str, session: Session, job: PremiumVideoJob) -> None:
    from importlib import import_module

    module = import_module(f"services.premium_video.{module_name}")
    getattr(module, attr)(session, job)


def _avatar_ready(job: PremiumVideoJob, plan: dict) -> bool:
    from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE

    if plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE:
        from services.premium_video.avatar import continuous_avatar_ready

        return continuous_avatar_ready(job)
    timeline = _load(job.timeline_json)
    avatar_paths = {
        str(line.get("id") or ""): str(line.get("avatar_path") or "")
        for line in timeline.get("lines") or []
        if isinstance(line, dict)
    }
    needed = [
        str(line.get("id") or "")
        for line in plan.get("lines") or []
        if isinstance(line, dict) and line.get("on_camera")
    ]
    if not needed:
        return False
    from src.utils.paths import resolve_local_asset_path

    for line_id in needed:
        resolved = resolve_local_asset_path(avatar_paths.get(line_id) or "")
        if resolved is None or not resolved.is_file():
            return False
    return True


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _open_related_story(session: Session, pack: dict, story_id: str) -> str:
    related = [dict(row) for row in pack.get("related") or []]
    item = next((row for row in related if row.get("story_id") == story_id), None)
    if item is None:
        return "没有这个相关主题"
    if item.get("loaded"):
        pack["related"] = related
        return "这个相关主题已经装入"
    story = session.get(Story, item.get("story_id"))
    primary = session.get(IngestedArticle, story.primary_article_id) if story and story.primary_article_id else None
    raw = ((primary.content_text or primary.summary or "") if primary is not None else "")
    used = sum(len(row.get("text") or "") for row in related if row.get("loaded"))
    room = RELATED_CHAR_CAP - used
    if room <= 0:
        item["open_error"] = "相关主题已到 20000 字"
        pack["related"] = related
        return item["open_error"]
    text = raw[:8000]
    truncated = len(raw) > 8000 or len(text) > room
    if len(text) > room:
        text = text[:room]
    item["loaded"] = bool(text)
    item["text"] = text
    item["truncated"] = truncated
    item["open_error"] = ""
    pack["related"] = related
    return "已装入相关主题"


def _append_node(session: Session, pack: dict, node_id: str) -> str:
    related = [dict(row) for row in pack.get("related") or []]
    if len(related) >= 5:
        return "相关主题已到上限"
    loaded_ids = [
        row["id"]
        for row in pack.get("articles") or []
        if isinstance(row, dict) and row.get("loaded") and row.get("id")
    ]
    found = related_stories(session, article_ids=loaded_ids, seed_node_ids=[node_id], limit=5)
    known = {row.get("story_id") for row in related}
    added = 0
    for row in found:
        if row["story_id"] in known or len(related) >= 5:
            continue
        related.append({
            "story_id": row["story_id"],
            "title": row["title"],
            "reason": row["reason"],
            "direct": row["direct"],
            "loaded": False,
            "text": "",
        })
        added += 1
    pack["related"] = related
    if len(related) >= 5 and added == 0:
        return "相关主题已到上限"
    return f"已追加 {added} 条相关主题" if added else "没有找到新的相关主题"
