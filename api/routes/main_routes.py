"""主要页面路由"""
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pathlib import Path
from datetime import datetime
from typing import BinaryIO
from loguru import logger
import asyncio
import os

from src.models.github_models import GitHubVoiceoverRequest, GitHubVoiceoverResponse
from src.utils.config import Config

router = APIRouter()

_SHELL_BOOT = """<script>
/* ainews-shell-boot */
(function () {
  var ALLOW = {"/":1,"/ingestion-library":1,"/crawl-jobs":1,"/knowledge-graph":1,"/media-jobs":1,"/image-asset-library":1,"/bgm-library":1,"/hot-radar":1,"/channel-radar":1,"/pattern-lab":1,"/viral-ref":1,"/video-maker":1,"/github-video-maker":1,"/digital-human":1,"/scrape":1,"/publish-center":1,"/publish-accounts":1,"/publish-queue":1,"/publish-metrics":1,"/publish-comments":1,"/candidate-pool":1,"/settings":1,"/video-editor3":1,"/system-logs":1,"/design-system":1,"/media-agent":1};
  function allowed(path) {
    if (path === "/premium-video" || path.indexOf("/premium-video/") === 0) return true;
    return !!ALLOW[path];
  }
  function norm(path) {
    var p = path || "/";
    if (p.length > 1 && p.charAt(p.length - 1) === "/") p = p.slice(0, -1);
    if (p === "/model-settings") return "/settings";
    if (p === "/index.html") return "/";
    return p;
  }
  function withEmbed(url) {
    var u = new URL(url, location.href);
    u.searchParams.set("embed", "1");
    return u.pathname + u.search + u.hash;
  }
  if (new URLSearchParams(location.search).get("embed") === "1") {
    document.documentElement.setAttribute("data-embed", "1");
    if (window.top !== window.self) {
      document.addEventListener("click", function (event) {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        var a = event.target && event.target.closest && event.target.closest("a[href]");
        if (!a || a.target === "_blank" || a.hasAttribute("download")) return;
        var url;
        try { url = new URL(a.href, location.href); } catch (e) { return; }
        if (url.origin !== location.origin || !allowed(norm(url.pathname))) return;
        event.preventDefault();
        window.parent.postMessage({ type: "ainews-open", href: url.pathname + url.search + url.hash }, location.origin);
      }, true);
    }
    return;
  }
  if (window.top !== window.self) {
    window.stop();
    location.replace(withEmbed(location.href));
    return;
  }
  if (norm(location.pathname) === "/app") return;
  if (!allowed(norm(location.pathname))) return;
  window.stop();
  location.replace("/app?open=" + encodeURIComponent(location.pathname + location.search + location.hash));
})();
</script>
"""


def _inject_shell_boot(html: str) -> str:
    head_at = html.lower().find("<head")
    if head_at < 0:
        return _SHELL_BOOT + html
    head_end = html.find(">", head_at)
    if head_end < 0:
        return _SHELL_BOOT + html
    return html[: head_end + 1] + _SHELL_BOOT + html[head_end + 1 :]


def _read_static_html(name: str, *, inject_shell_boot: bool = True) -> str:
    path = Config.ROOT_DIR / "static" / name
    if not path.is_file():
        raise HTTPException(status_code=500, detail=f"页面文件不存在: {path}")
    html = path.read_text(encoding="utf-8")
    if inject_shell_boot:
        html = _inject_shell_boot(html)
    return html


@router.get("/", response_class=HTMLResponse)
async def root():
    """工作台 Dashboard"""
    return _read_static_html("dashboard.html")


@router.get("/app", response_class=HTMLResponse)
async def app_shell_page():
    """固定外壳：左侧导航、最近标签、业务页 iframe。"""
    return _read_static_html("app_shell.html", inject_shell_boot=False)


@router.get("/scrape", response_class=HTMLResponse)
async def scrape_page():
    """内容抓取（原主页）"""
    return _read_static_html("scrape.html")

@router.get("/video-maker", response_class=HTMLResponse)
async def video_maker_page():
    """视频制作页面"""
    return _read_static_html("video_maker.html")

@router.get("/video-editor3", response_class=HTMLResponse)
async def video_editor3_page():
    """视频文字编辑器页面"""
    return _read_static_html("video_editor3.html")

@router.get("/github-video-maker", response_class=HTMLResponse)
async def github_video_maker_page():
    """GitHub项目视频制作页面"""
    return _read_static_html("github_video_maker.html")

@router.get("/digital-human", response_class=HTMLResponse)
async def digital_human_page():
    """数字人视频生成页面"""
    return _read_static_html("digital_human.html")

@router.get("/ingestion-library", response_class=HTMLResponse)
async def ingestion_library_page():
    """资讯库：定时抓取入库文章的浏览与选题"""
    return _read_static_html("ingestion_library.html")


@router.get("/knowledge-graph", response_class=HTMLResponse)
async def knowledge_graph_page():
    """知识图谱：浏览节点、一跳关系和待确认候选。"""
    return _read_static_html("knowledge_graph.html")


@router.get("/premium-video/{job_id}")
async def premium_video_page(job_id: str):
    return RedirectResponse(url=f"/media-agent?work={job_id}", status_code=302)


@router.get("/crawl-jobs", response_class=HTMLResponse)
async def crawl_jobs_page():
    """抓取任务：资讯抓取队列与 Worker 重启"""
    return _read_static_html("crawl_jobs.html")


@router.get("/media-jobs", response_class=HTMLResponse)
async def media_jobs_page():
    """出片任务：媒体流水线队列与执行日志"""
    return _read_static_html("media_jobs.html")


@router.get("/media-agent", response_class=HTMLResponse)
async def media_agent_page():
    """自媒体 Agent：把一篇资讯做成成片。"""
    return _read_static_html("media_agent.html")


@router.get("/pattern-lab", response_class=HTMLResponse)
async def pattern_lab_page():
    """打法学习：贴文拆卡、发布当前打法、看发布结果"""
    return _read_static_html("pattern_lab.html")


@router.get("/viral-ref", response_class=HTMLResponse)
async def viral_ref_page():
    """爆款拆解：手动上传 MP4 → 结构 / 语音 / 关键帧拆解"""
    return _read_static_html("viral_ref.html")


@router.get("/design-system", response_class=HTMLResponse)
async def design_system_page():
    """设计系统组件展示（静态 Storybook）"""
    return _read_static_html("design-system.html")


@router.get("/hot-radar", response_class=HTMLResponse)
async def hot_radar_page():
    """热榜雷达：新浪 AI 热榜快照与文章命中详情"""
    return _read_static_html("hot_radar.html")


@router.get("/channel-radar", response_class=HTMLResponse)
async def channel_radar_page():
    """视频号雷达试点：验证账号作品与关键词搜索数据源。"""
    return _read_static_html("channel_radar_pilot.html")


@router.get("/image-asset-library", response_class=HTMLResponse)
async def image_asset_library_page():
    """配图素材库：浏览与搜索已评估配图"""
    return _read_static_html("image_asset_library.html")


@router.get("/bgm-library", response_class=HTMLResponse)
async def bgm_library_page():
    """BGM 曲库：试听现有音乐并上传可持久化的自定义曲目。"""
    return _read_static_html("bgm_library.html")


@router.get("/settings", response_class=HTMLResponse)
async def settings_page():
    """系统配置：模型 + 爬取设定"""
    return _read_static_html("settings.html")


@router.get("/system-logs", response_class=HTMLResponse)
async def system_logs_page():
    """系统日志：查看 data/logs 下的运行日志"""
    return _read_static_html("system_logs.html")


@router.get("/model-settings", response_class=HTMLResponse)
async def model_settings_page():
    """兼容旧链接 → 系统配置"""
    return _read_static_html("settings.html")

@router.get("/publish-queue", response_class=HTMLResponse)
async def publish_queue_page():
    """发布队列"""
    return _read_static_html("publish_queue.html")


@router.get("/publish-center", response_class=HTMLResponse)
async def publish_center_page():
    """发布设置：策略灰度、自动发布与快速发布"""
    return _read_static_html("publish_center.html")


@router.get("/publish-accounts", response_class=HTMLResponse)
async def publish_accounts_page():
    """账号绑定"""
    return _read_static_html("publish_accounts.html")


@router.get("/publish-metrics", response_class=HTMLResponse)
async def publish_metrics_page():
    """已发布数据"""
    return _read_static_html("publish_metrics.html")


@router.get("/publish-comments", response_class=HTMLResponse)
async def publish_comments_page():
    """评论管理"""
    return _read_static_html("publish_comments.html")


@router.get("/candidate-pool", response_class=HTMLResponse)
async def candidate_pool_page():
    """候选池"""
    return _read_static_html("candidate_pool.html")

@router.get("/health")
async def health():
    """健康检查"""
    return {"status": "ok", "message": "服务运行正常"}

@router.get("/api/list-title-fonts")
async def list_title_fonts():
    """主标题字体预设（与 utils.video_utils 中成片主标题一致）。"""
    try:
        from utils.video_utils import title_font_presets_for_api

        return {"success": True, "fonts": title_font_presets_for_api()}
    except Exception as e:
        logger.error(f"列出主标题字体失败: {e}")
        return {"success": False, "message": str(e), "fonts": []}


@router.get("/api/list-music-files")
async def list_music_files():
    """列出 static/music 目录下的所有 MP3 文件"""
    try:
        from services.ingestion.bgm_library import list_tracks

        tracks = list_tracks()
        featured = {"Memories": "Memories（案例）"}
        files_info = []
        for item in tracks:
            name = featured.get(Path(item["filename"]).stem, item["name"])
            files_info.append({
                "path": item["path"],
                "name": name,
                "url": item["url"],
                "topic": item["topic"],
                "enabled": item["enabled"],
            })
        return {"success": True, "count": len(files_info), "files": files_info}
    except Exception as e:
        logger.error(f"列出音乐文件失败：{e}")
        return {"success": False, "message": str(e), "files": []}


@router.get("/api/bgm/library")
async def get_bgm_library():
    """返回内置与用户 BGM 曲目，供曲库页面和选曲控件共用。"""
    try:
        from services.ingestion.bgm_library import list_tracks

        items = list_tracks()
        return {"success": True, "count": len(items), "items": items}
    except Exception as exc:
        logger.error(f"读取 BGM 曲库失败：{exc}")
        raise HTTPException(status_code=500, detail="读取 BGM 曲库失败") from exc


@router.post("/api/bgm/library")
async def upload_bgm_library(
    audio: UploadFile = File(...),
    name: str = Form(default=""),
    topic: str = Form(default="general"),
    enabled: str = Form(default="true"),
):
    """上传 MP3 到用户数据目录，并记录展示名、题材和自动配乐开关。"""
    try:
        content = await audio.read()
        from services.ingestion.bgm_library import save_upload

        item = save_upload(
            audio.filename or "upload.mp3",
            content,
            name=name,
            topic=topic,
            enabled=str(enabled).strip().lower() not in {"0", "false", "off", "no"},
        )
        return {"success": True, "message": "BGM 添加成功", "item": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(f"上传 BGM 失败：{exc}")
        raise HTTPException(status_code=500, detail="上传 BGM 失败") from exc


@router.get("/api/list-background-images")
async def list_background_images():
    """列出 static/imgs 下默认底图及 static/imgs/backgrounds/ 中的图片，供 GitHub 成片选择。"""
    try:
        exts = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        files_info = []
        seen = set()

        def add_if_file(rel: str):
            p = Path(rel)
            if not p.is_file():
                return
            key = str(p.resolve())
            if key in seen:
                return
            seen.add(key)
            files_info.append({
                "path": str(p).replace("\\", "/"),
                "name": p.stem.replace("_", " ") or p.name,
            })

        add_if_file("static/imgs/bg.png")

        bg_dir = Path("static/imgs/backgrounds")
        bg_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(bg_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in exts:
                add_if_file(str(f).replace("\\", "/"))

        return {"success": True, "count": len(files_info), "files": files_info}
    except Exception as e:
        logger.error(f"列出背景图失败：{e}")
        return {"success": False, "message": str(e), "files": []}


@router.post("/api/upload-background-image")
async def upload_background_image(image: UploadFile = File(...)):
    """上传成片背景图到 static/imgs/backgrounds/（仅 static/ 下路径可供成片使用）。"""
    try:
        allowed_types = [
            "image/jpeg",
            "image/png",
            "image/webp",
            "image/gif",
            "image/bmp",
        ]
        if image.content_type not in allowed_types:
            raise HTTPException(status_code=400, detail="不支持的图片格式")

        content = await image.read()
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="文件大小超过10MB限制")

        upload_dir = Path("static/imgs/backgrounds")
        upload_dir.mkdir(parents=True, exist_ok=True)

        import uuid

        ext = Path(image.filename or "").suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"):
            ext = ".png"
        unique_filename = f"{uuid.uuid4().hex}{ext}"
        file_path = upload_dir / unique_filename

        with open(file_path, "wb") as buffer:
            buffer.write(content)

        rel = str(file_path).replace("\\", "/")
        logger.info(f"背景图上传成功: {image.filename} -> {rel}")

        return {
            "success": True,
            "message": "上传成功",
            "path": rel,
            "filename": unique_filename,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"背景图上传失败: {e}")
        raise HTTPException(status_code=500, detail=f"上传失败: {str(e)}")


@router.get("/api/list-subtitle-fonts")
async def list_subtitle_fonts():
    """
    字幕烧录可选字体：系统常见字体 + static/fonts/subtitle 下的自定义 TTF/OTF/TTC。
    将字体文件放入 static/fonts/subtitle/ 后重启服务即可出现在列表中。
    """
    try:
        from utils.subtitle_fonts import subtitle_fonts_for_api

        return subtitle_fonts_for_api()
    except Exception as e:
        logger.error(f"列出字幕字体失败: {e}")
        return {"success": False, "message": str(e), "fonts": [], "fontsdir": ""}


@router.post("/api/render-voiceover", response_model=GitHubVoiceoverResponse)
async def render_voiceover_standalone(request: GitHubVoiceoverRequest):
    """
    主页第五步：为任意基底视频添加 TTS 配音与字幕（与 /api/github/projects/.../voiceover 相同逻辑，不依赖 GitHub 项目）。
    """
    base = request.base_video_path.strip().lstrip("/")
    base_path = Path(base)
    if not base_path.is_file():
        raise HTTPException(status_code=400, detail=f"基底视频不存在: {request.base_video_path}")

    from services.github_voiceover_service import render_voiceover_for_video

    ok, msg, final_url, srt_url = await render_voiceover_for_video(
        base_video_path=base_path,
        script=request.script,
        voice=request.voice or "zh-CN-XiaoxiaoNeural",
        voice_clone_audio_path=request.voice_clone_audio_path,
        mix_bgm=request.mix_bgm,
        bgm_gain_db=request.bgm_gain_db,
        narration_gain_db=request.narration_gain_db,
        burn_subtitles=request.burn_subtitles,
        tts_rate=(request.tts_rate or "+25%").strip(),
        subtitle_fontname=request.subtitle_fontname or "Microsoft YaHei",
        subtitle_fontsize=request.subtitle_fontsize,
        subtitle_margin_bottom_percent=float(request.subtitle_margin_bottom_percent),
        subtitle_max_chars=request.subtitle_max_chars,
    )
    if not ok:
        raise HTTPException(status_code=500, detail=msg or "配音合成失败")
    return GitHubVoiceoverResponse(
        success=True,
        message=msg or "完成",
        final_video_path=final_url,
        srt_path=srt_url,
    )


@router.post("/api/upload-voice-clone-audio")
async def upload_voice_clone_audio(audio: UploadFile = File(...)):
    """上传 IndexTTS 声音克隆参考音频。"""
    try:
        allowed_types = {
            "audio/wav",
            "audio/x-wav",
            "audio/mpeg",
            "audio/mp3",
            "audio/flac",
            "audio/x-flac",
            "audio/ogg",
            "audio/webm",
            "audio/mp4",
            "audio/aac",
            "audio/x-aac",
            "audio/x-m4a",
            "video/mp4",
            "application/octet-stream",
        }
        suffix = Path(audio.filename or "").suffix.lower()
        allowed_suffixes = {".wav", ".mp3", ".flac", ".ogg", ".webm", ".m4a", ".mp4", ".aac"}
        if audio.content_type not in allowed_types and suffix not in allowed_suffixes:
            raise HTTPException(status_code=400, detail="不支持的音频格式，请上传 wav/mp3/flac/ogg/webm/m4a/aac")

        content = await audio.read()
        if len(content) > 50 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="音频文件超过50MB限制")
        if not content:
            raise HTTPException(status_code=400, detail="音频文件为空")

        out_dir = Path("data/voice_clones")
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_suffix = suffix if suffix in allowed_suffixes else ".wav"
        filename = f"voice_clone_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{safe_suffix}"
        out_path = out_dir / filename
        out_path.write_bytes(content)
        return {
            "success": True,
            "message": "上传成功",
            "path": f"/{out_path.as_posix()}",
            "filename": filename,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"声音克隆音频上传失败: {e}")
        raise HTTPException(status_code=500, detail=f"上传失败: {str(e)}")


@router.post("/upload-local-image")
async def upload_local_image(image: UploadFile = File(...)):
    """上传单个本地图片文件"""
    try:
        # 验证文件类型
        allowed_types = ['image/jpeg', 'image/png', 'image/gif', 'image/webp', 'image/bmp']
        if image.content_type not in allowed_types:
            raise HTTPException(status_code=400, detail="不支持的图片格式")
        
        # 验证文件大小（10MB限制）
        content = await image.read()
        if len(content) > 10 * 1024 * 1024:  # 10MB
            raise HTTPException(status_code=400, detail="文件大小超过10MB限制")
        
        # 重置文件指针
        await image.seek(0)
        
        # 创建上传目录
        upload_dir = Path("data/local_uploads") / datetime.now().strftime("%Y%m%d")
        upload_dir.mkdir(parents=True, exist_ok=True)
        
        # 生成唯一文件名
        import uuid
        file_extension = Path(image.filename).suffix if image.filename else ".jpg"
        unique_filename = f"{uuid.uuid4()}{file_extension}"
        file_path = upload_dir / unique_filename
        
        # 保存文件（在线程中跑，避免阻塞 event loop）
        def _write_file():
            with open(file_path, "wb") as buffer:
                buffer.write(content)
        await asyncio.to_thread(_write_file)
        
        # 返回相对路径
        relative_path = str(file_path.relative_to(Path("."))).replace("\\", "/")
        image_path = f"/{relative_path}"
        
        logger.info(f"本地图片上传成功: {image.filename} -> {image_path}")
        
        return {
            "success": True,
            "message": "图片上传成功",
            "image_path": image_path,
            "filename": image.filename,
            "size": len(content)
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"本地图片上传失败: {e}")
        raise HTTPException(status_code=500, detail=f"上传失败: {str(e)}")


_LOCAL_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".avi", ".mkv"}
_LOCAL_VIDEO_MAX_BYTES = 200 * 1024 * 1024


def _local_video_stream_upload_enabled() -> bool:
    value = os.getenv("AINEWS_LOCAL_VIDEO_STREAM_UPLOAD", "1").strip().lower()
    return value not in {"0", "false", "off", "no"}


def _persist_local_upload_video(
    *,
    content: bytes | None = None,
    source: Path | None = None,
    original_name: str,
    ext: str,
) -> dict[str, object]:
    import shutil
    import uuid

    from src.utils.paths import path_relative_to_data, to_data_url_path

    suffix = (ext or "").lower()
    if suffix not in _LOCAL_VIDEO_EXTS:
        suffix = ".mp4"
    upload_dir = Config.DATA_DIR / "local_uploads" / datetime.now().strftime("%Y%m%d")
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_path = upload_dir / f"{uuid.uuid4()}{suffix}"
    if source is not None:
        shutil.copy2(source, file_path)
    elif content is not None:
        file_path.write_bytes(content)
    else:
        raise ValueError("content or source required")
    video_url_path = to_data_url_path(path_relative_to_data(file_path.resolve()))
    size = file_path.stat().st_size
    return {
        "success": True,
        "message": "视频上传成功",
        "video_path": video_url_path,
        "image_path": video_url_path,
        "filename": original_name,
        "size": size,
    }


def _persist_local_upload_stream(
    *,
    source: BinaryIO,
    original_name: str,
    ext: str,
) -> dict[str, object]:
    import os
    import uuid

    from src.utils.paths import path_relative_to_data, to_data_url_path

    suffix = (ext or "").lower()
    if suffix not in _LOCAL_VIDEO_EXTS:
        suffix = ".mp4"
    upload_dir = Config.DATA_DIR / "local_uploads" / datetime.now().strftime("%Y%m%d")
    upload_dir.mkdir(parents=True, exist_ok=True)
    token = str(uuid.uuid4())
    file_path = upload_dir / f"{token}{suffix}"
    temp_path = upload_dir / f".{token}.part"
    size = 0
    try:
        with temp_path.open("xb") as destination:
            while True:
                chunk = source.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > _LOCAL_VIDEO_MAX_BYTES:
                    raise HTTPException(status_code=400, detail="文件大小超过200MB限制")
                destination.write(chunk)
        os.replace(temp_path, file_path)
        video_url_path = to_data_url_path(path_relative_to_data(file_path.resolve()))
        return {
            "success": True,
            "message": "视频上传成功",
            "video_path": video_url_path,
            "image_path": video_url_path,
            "filename": original_name,
            "size": size,
        }
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("本地视频临时文件清理失败: {}", exc)


def _store_local_upload_video(*, source: Path, original_name: str) -> dict[str, object]:
    return _persist_local_upload_video(
        source=source,
        original_name=original_name or source.name,
        ext=source.suffix,
    )


@router.post("/api/import-local-video-path")
async def import_local_video_path(payload: dict):
    """桌面壳选文件后按绝对路径复制到 data/local_uploads（Web 选文件仍走 multipart 上传）。"""
    source_path = str(payload.get("source_path") or "").strip()
    if not source_path:
        raise HTTPException(status_code=400, detail="缺少 source_path")
    source = Path(source_path).expanduser().resolve()
    if not source.is_file():
        raise HTTPException(status_code=400, detail=f"文件不存在: {source_path}")
    if source.suffix.lower() not in _LOCAL_VIDEO_EXTS:
        raise HTTPException(
            status_code=400,
            detail="不支持的视频格式，请使用 MP4、WebM、MOV、AVI 或 MKV",
        )
    size = source.stat().st_size
    if size > _LOCAL_VIDEO_MAX_BYTES:
        raise HTTPException(status_code=400, detail="文件大小超过200MB限制")
    try:
        result = await asyncio.to_thread(
            _store_local_upload_video,
            source=source,
            original_name=source.name,
        )
        logger.info(f"本地视频路径导入成功: {source} -> {result.get('video_path')}")
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"本地视频路径导入失败: {exc}")
        raise HTTPException(status_code=500, detail=f"导入失败: {exc}") from exc


@router.post("/upload-local-video")
def upload_local_video(video: UploadFile = File(...)):
    """上传单个本地视频文件（与主页本地上传共用目录）"""
    try:
        allowed_types = {
            "video/mp4",
            "video/webm",
            "video/quicktime",
            "video/x-msvideo",
            "video/x-matroska",
        }
        video_exts = _LOCAL_VIDEO_EXTS
        ct = (video.content_type or "").split(";")[0].strip().lower()
        ext_ok = Path(video.filename or "").suffix.lower() in video_exts
        if ct not in allowed_types and not (ct in ("", "application/octet-stream") and ext_ok):
            raise HTTPException(
                status_code=400,
                detail="不支持的视频格式，请使用 MP4、WebM、MOV、AVI 或 MKV",
            )

        ext = Path(video.filename or "").suffix.lower()
        original_name = video.filename or "video.mp4"
        if _local_video_stream_upload_enabled():
            result = _persist_local_upload_stream(
                source=video.file,
                original_name=original_name,
                ext=ext,
            )
        else:
            content = video.file.read()
            if len(content) > _LOCAL_VIDEO_MAX_BYTES:
                raise HTTPException(status_code=400, detail="文件大小超过200MB限制")
            result = _persist_local_upload_video(
                content=content,
                original_name=original_name,
                ext=ext,
            )
        logger.info(f"本地视频上传成功: {video.filename} -> {result.get('video_path')}")
        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"本地视频上传失败: {e}")
        raise HTTPException(status_code=500, detail=f"上传失败: {str(e)}") from e
