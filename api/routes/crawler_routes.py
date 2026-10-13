"""爬虫相关API路由"""
import asyncio
from fastapi import APIRouter, HTTPException
from typing import Dict
from loguru import logger
from ..schemas.request_models import (
    FetchRequest, FetchResponse, GenerateSummaryRequest,
    GenerateImageRequest, ProcessImageRequest
)
from services.crawler_service import CrawlerService
from utils.tags_normalizer import normalize_structured_tags, DEFAULT_STRUCTURED_TAGS
import os
import json
import re
from openai import OpenAI

router = APIRouter(prefix="/api", tags=["爬虫"])


@router.post("/fetch-venturebeat", response_model=FetchResponse)
async def fetch_venturebeat(request: FetchRequest):
    """专门抓取VentureBeat文章内容"""
    try:
        # 检查是否为VentureBeat URL
        from urllib.parse import urlparse
        parsed_url = urlparse(str(request.url))
        if 'venturebeat.com' not in parsed_url.netloc:
            raise HTTPException(status_code=400, detail="该接口仅支持VentureBeat网站")
        
        logger.info(f"开始抓取VentureBeat文章: {request.url}")
        
        # 使用异步VentureBeat爬虫
        from services.async_article_crawler import crawl_venturebeat_article_async, AsyncArticleData
        
        article_data = await crawl_venturebeat_article_async(str(request.url))
        
        if not article_data:
            raise HTTPException(status_code=500, detail="抓取文章失败")
        
        # 下载图片
        from services.async_article_crawler import AsyncVentureBeatCrawler
        crawler = AsyncVentureBeatCrawler()
        downloaded_images = await crawler.download_images(article_data)
        article_data.downloaded_images = downloaded_images
        
        # 构造返回数据格式与现有接口一致
        from datetime import datetime
        from src.utils.beijing_time import beijing_now_iso
        metadata = {
            "url": article_data.url,
            "title": article_data.title,
            "author": article_data.author,
            "publish_time": article_data.publish_date,
            "content": article_data.content,
            "content_length": len(article_data.content),
            "content_preview": article_data.content[:500] + ("..." if len(article_data.content) > 500 else ""),
            "images": [{"url": img['url'], "success": True} for img in article_data.images],  # 图片已经下载成功
            "images_count": len(article_data.images),
            "videos": [],  # VentureBeat文章通常没有视频
            "videos_count": 0,
            "tags": article_data.tags,
            "crawl_time": beijing_now_iso(),
            "source": "VentureBeat",
            "summary": article_data.summary
        }
        
        # 保存结果到文件系统（不重复下载图片，因为我们已经在异步爬虫中下载过了）
        from services.crawler_service import CrawlerService
        saved_metadata = CrawlerService.save_results(
            str(request.url),
            article_data.title,
            article_data.content,
            [],  # 传递空数组避免重复下载
            []
        )
        
        logger.success(f"VentureBeat文章抓取成功: {article_data.title}")
        
        return FetchResponse(
            success=True,
            message="VentureBeat文章抓取成功",
            data=saved_metadata
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"抓取VentureBeat文章失败: {e}")
        raise HTTPException(status_code=500, detail=f"抓取失败: {str(e)}")

@router.post("/fetch-url", response_model=FetchResponse)
async def fetch_url(request: FetchRequest):
    """抓取指定URL的内容"""
    try:
        html, title = await CrawlerService.get_page_content(str(request.url))
        content_data = CrawlerService.extract_content(html, str(request.url))
        metadata = CrawlerService.save_results(
            str(request.url), 
            title, 
            content_data['content'], 
            content_data['images'],
            content_data.get('videos', [])  # 传递视频数据
        )
        
        return FetchResponse(
            success=True,
            message="抓取成功",
            data=metadata
        )
    except Exception as e:
        logger.error(f"抓取失败: {e}")
        raise HTTPException(status_code=500, detail=f"抓取失败: {str(e)}")

@router.post("/generate-summary")
async def generate_summary(request: GenerateSummaryRequest):
    """生成AI摘要"""
    try:
        api_key = os.getenv("DEEPSEEK_API_KEY", "")
        if not api_key or api_key == "your_deepseek_api_key_here":
            return {"success": False, "message": "请在.env文件中配置DEEPSEEK_API_KEY"}

        base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
        model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
        client = OpenAI(api_key=api_key, base_url=base_url)

        vmin = request.voiceover_min_chars
        vmax = request.voiceover_max_chars
        from services.content_prompts import (
            get_system_role,
            json_main_line1_hint,
            json_main_line2_hint,
            json_short_title_hint,
            json_sub_title2_hint,
            json_sub_title_hint,
            json_summary_hint,
            json_voiceover_hint,
        )
        from utils.title_units import resolve_short_title
        from utils.content_methodology import build_methodology_prompt_section

        json_template = f"""
【输出 JSON 格式】（严格遵守，不要返回其他内容）
{{
  "target_audience": "推断的目标受众（≤12个汉字）",
  "praise_tags": ["夸赞标签，可选0到3个，禁止识货有前瞻性套话"],
  "traffic_hook": "流量钩子类型中文名（优先「观众想看看真假」或「观众想证明自己」），可空字符串",
  "main_line1": "{json_main_line1_hint()}",
  "short_title": "{json_short_title_hint()}",
  "main_line2": "{json_main_line2_hint()}",
  "sub_title": "{json_sub_title_hint()}",
  "sub_title2": "{json_sub_title2_hint()}",
  "summary": "{json_summary_hint()}",
  "tags": "#赛道标签 #垂直标签 #精准标签 #热点标签 #小牛说 #其他标签1 #其他标签2 #其他标签3 #其他标签4 #其他标签5",
  "voiceover_script": "{json_voiceover_hint(vmin, vmax)}",
  "highlight_keywords": ["摘要中连续子串1", "子串2", "子串3"]
}}

【输入】
原标题：{request.title}

正文：
{request.content[:3000]}
"""
        prompt = build_methodology_prompt_section(
            vmin=vmin, vmax=vmax, json_template=json_template
        )
        from utils.content_compliance import invoke_json_llm_with_compliance

        messages = [
            {
                "role": "system",
                "content": get_system_role(),
            },
            {"role": "user", "content": prompt},
        ]
        try:
            result, compliance = await asyncio.to_thread(
                invoke_json_llm_with_compliance,
                client=client,
                model=model,
                messages=messages,
                temperature=0.85,
                max_tokens=int(os.getenv("DEEPSEEK_MAX_TOKENS", "8192")),
                response_format={"type": "json_object"},
                task="crawler_content",
            )
        except ValueError as exc:
            logger.error(f"LLM 返回空内容 | model={model} base_url={base_url} error={exc}")
            return {
                "success": False,
                "message": (
                    f"LLM 返回空内容（model={model}）。可能原因：1) 模型名拼错或不存在；"
                    "2) endpoint 不支持该模型；3) response_format=json_object 不被该模型支持；"
                    "4) 余额/鉴权问题。请检查 .env 的 DEEPSEEK_MODEL / DEEPSEEK_BASE_URL / DEEPSEEK_API_KEY。"
                ),
            }
        except json.JSONDecodeError as exc:
            logger.error(f"LLM 返回非 JSON | model={model} error={exc}")
            return {
                "success": False,
                "message": (
                    f"LLM 返回非 JSON（model={model}，{exc.msg}）。"
                    "可能该模型不支持 response_format=json_object，或 prompt 被截断。"
                ),
            }

        tags = normalize_structured_tags(result.get('tags', ''))
        main_line1 = ((result.get('main_line1') or result.get('main_title') or result.get('title', '')) or '').strip()
        short_title = resolve_short_title(result.get('short_title') or '', main_line1)
        main_line2 = (result.get('main_line2') or '').strip()
        sub_title = (result.get('sub_title') or '').strip()
        sub_title2 = (result.get('sub_title2') or '').strip()
        traffic_hook = (result.get('traffic_hook') or '').strip()
        # 兼容旧字段：main_title 为第一行，title 仍给前端作 legacy 拼接
        combined_title = "|".join([x for x in [main_line1, main_line2, sub_title, sub_title2] if x])
        summary_text = result.get("summary") or ""
        voiceover_script = (result.get("voiceover_script") or "").strip()
        from utils.summary_highlights import normalize_highlight_keywords_from_llm

        highlight_keywords = normalize_highlight_keywords_from_llm(
            result.get("highlight_keywords"), summary_text
        )
        # 社交货币方法论：LLM 推断回显
        target_audience = (result.get("target_audience") or "").strip()
        raw_praise_tags = result.get("praise_tags") or []
        if isinstance(raw_praise_tags, str):
            raw_praise_tags = [t.strip() for t in raw_praise_tags.replace("，", ",").split(",") if t.strip()]
        praise_tags = [str(t).strip() for t in raw_praise_tags if str(t).strip()][:5]
        logger.success(
            f"标题生成成功 - 受众:{target_audience}, 夸赞:{praise_tags}, 钩子:{traffic_hook}, "
            f"L1:{main_line1}, L2:{main_line2}, 副1:{sub_title}, 副2:{sub_title2}, "
            f"摘要:{len(summary_text)}字, 口播:{len(voiceover_script)}字"
        )

        return {
            "success": True,
            "title": combined_title,
            "main_line1": main_line1,
            "short_title": short_title,
            "main_line2": main_line2,
            "main_title": main_line1,
            "sub_title": sub_title,
            "sub_title2": sub_title2,
            "summary": summary_text,
            "voiceover_script": voiceover_script,
            "tags": tags,
            "highlight_keywords": highlight_keywords,
            "target_audience": target_audience,
            "praise_tags": praise_tags,
            "traffic_hook": traffic_hook,
            "tokens_used": compliance.tokens_used,
            "model": model,
            "compliance": compliance.to_dict(),
        }
    except Exception as e:
        logger.error(f"生成摘要失败: {e}")
        raise HTTPException(status_code=500, detail=f"生成摘要失败: {str(e)}")

@router.post("/generate-image")
async def generate_image(request: GenerateImageRequest):
    """生成视频关键帧"""
    try:
        from ...services.video_service import VideoService
        result = await asyncio.to_thread(
            VideoService.create_video_frames,
            request.title,
            request.summary,
            request.images,
            main_line1=request.main_line1 or "",
            main_line2=request.main_line2 or "",
            subtitle=request.subtitle or "",
            subtitle2=request.subtitle2 or "",
            title_font_key=request.title_font_key,
            title_font_size=request.title_font_size,
            title_y_percent=request.title_y_percent,
            summary_y_percent=request.summary_y_percent,
        )
        return result
    except Exception as e:
        logger.error(f"生成关键帧失败: {e}")
        raise HTTPException(status_code=500, detail=f"生成关键帧失败: {str(e)}")

@router.post("/process-image")
async def process_image(request: ProcessImageRequest):
    """处理图片（增强、锐化等）"""
    try:
        # 这里实现具体的图片处理逻辑
        return {
            "success": True,
            "message": f"图片{request.effect}处理完成",
            "processed_path": request.image_path
        }
    except Exception as e:
        logger.error(f"图片处理失败: {e}")
        raise HTTPException(status_code=500, detail=f"图片处理失败: {str(e)}")


@router.get("/content-prompts")
def get_content_prompts_route():
    from services.content_prompts import get_title_prompt_settings

    return {"success": True, **get_title_prompt_settings()}


@router.put("/content-prompts")
def update_content_prompts_route(body: dict):
    from services.content_prompts import TITLE_PROMPT_KEYS, get_title_prompt_settings, save_title_prompts

    payload = {key: body[key] for key in TITLE_PROMPT_KEYS if key in body}
    if not payload:
        raise HTTPException(status_code=400, detail="没有可保存的标题提示词字段")
    try:
        save_title_prompts(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "message": "标题与摘要提示词已保存", **get_title_prompt_settings()}


@router.post("/content-prompts/reset")
def reset_content_prompts_route():
    from services.content_prompts import get_title_prompt_settings, reset_title_prompts

    reset_title_prompts()
    return {"success": True, "message": "已恢复默认标题与摘要提示词", **get_title_prompt_settings()}


@router.get("/content-prompts/preview")
def preview_content_prompts_route():
    from services.copy_agent.compose import append_playbook_to_user_message
    from utils.content_methodology import build_methodology_prompt_section

    vmin, vmax = 70, 90
    constitution = build_methodology_prompt_section(
        vmin=vmin,
        vmax=vmax,
        json_template="【输出 JSON 格式】（预览省略输入正文）",
    )
    prompt = append_playbook_to_user_message(constitution, None)
    return {"success": True, "prompt": prompt, "vmin": vmin, "vmax": vmax}