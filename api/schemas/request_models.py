"""API 请求数据模型"""
from pydantic import BaseModel, Field, HttpUrl, model_validator
from typing import List, Optional, Union


class FetchRequest(BaseModel):
    """抓取 URL 请求"""
    url: HttpUrl


class FetchResponse(BaseModel):
    """抓取响应"""
    success: bool
    message: str
    data: Optional[dict] = None


class ImageWithDuration(BaseModel):
    """带时长的图片信息"""
    path: str
    duration: Optional[float] = None  # null 表示使用视频原始时长
    has_zoom: bool = True  # 是否启用放大效果
    zoom_start_scale: float = 1.0  # 起始缩放比例
    zoom_end_scale: float = 1.08   # 结束缩放比例（较轻微放大）
    animation: Optional[str] = None  # None/"auto"=自动; 或 zoom_in/zoom_out/unfold/scroll_up/slide_left/slide_right/fade_in/drop_bounce
    scroll_after: Optional[bool] = None  # 入场动画结束后是否持续上滑；None/False=不上滑；True=上滑（scroll_up 动画本身已内置，此项对其无额外效果）
    image_y_offset_pct: float = Field(default=0.0, ge=-50.0, le=50.0)  # 图片纵向偏移（占画面高度百分比）；负数=上移，正数=下移，0=居中


class GenerateSummaryRequest(BaseModel):
    """生成AI摘要请求"""
    content: str
    images: List[str] = []
    title: str = ""
    voiceover_min_chars: int = Field(default=120, ge=20, le=4000)
    voiceover_max_chars: int = Field(default=400, ge=20, le=8000)

    @model_validator(mode="after")
    def normalize_voiceover_range(self):
        if self.voiceover_min_chars > self.voiceover_max_chars:
            self.voiceover_min_chars, self.voiceover_max_chars = (
                self.voiceover_max_chars,
                self.voiceover_min_chars,
            )
        return self


class GenerateImageRequest(BaseModel):
    """生成视频关键帧请求"""
    summary: str
    images: List[str] = []
    title: str = ""
    main_line1: str = ""
    main_line2: str = ""
    subtitle: str = ""
    subtitle2: str = ""  # 副标题第二行（流量钩子），可空
    title_font_key: Optional[str] = None  # 与 create-animated-video 一致，见 /api/list-title-fonts
    title_font_size: Optional[int] = None   # 主标题字号（px），默认 TITLE_MAIN_FONT_SIZE
    title_y_percent: Optional[float] = None  # 标题/副标题顶部位置，占画布高度百分比
    summary_y_percent: Optional[float] = None  # 摘要顶部基准位置，占画布高度百分比（会减去摘要高度）


class ProcessImageRequest(BaseModel):
    """处理图片请求"""
    image_path: str
    effect: str = "enhance"


class CreateVideoRequest(BaseModel):
    """创建视频请求"""
    frames_dir: str
    duration_per_frame: float = 3.5
    audio_path: str = ""


class RemoveWatermarkRequest(BaseModel):
    """去除水印请求"""
    image_path: str
    regions: List[dict] = []  # [{x, y, width, height}, ...]


class DetectWatermarkRequest(BaseModel):
    """检测水印请求"""
    image_path: str
    mode: str = "smart"
    corners: str = "all"
    force_corner: bool = False
    width_ratio: float | None = None
    height_ratio: float | None = None
    padding_px: int | None = None


class BorderItem(BaseModel):
    """单条边框参数"""
    x: int
    y: int
    width: int
    height: int
    color: str = "#ff0000"       # CSS 十六进制颜色，如 "#ff0000"
    line_width: int = 3


class DrawBordersRequest(BaseModel):
    """绘制边框请求"""
    image_path: str
    borders: List[BorderItem]


class CropImageRequest(BaseModel):
    """裁剪图片请求"""
    image_path: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ImageTextItem(BaseModel):
    """图片上的单条文字"""
    text: str = Field(min_length=1, max_length=200)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    color: str = "#ffffff"
    font_key: str = "msyhbd"
    font_size: int = Field(default=48, ge=12, le=200)


class DrawImageTextRequest(BaseModel):
    """在图片上绘制文字"""
    image_path: str
    texts: List[ImageTextItem]


class CreateAnimatedVideoRequest(BaseModel):
    """创建带动画视频请求"""
    summary: str
    # 支持两种格式：字符串数组（向后兼容）或带时长的对象数组
    images: List[Union[str, ImageWithDuration]] = []
    audio_path: str = ""
    title: str = ""  # 向后兼容：旧版 main|副标题，整段主标题会参与自动换行
    main_line1: str = ""  # 主标题第一行，12～16 汉字当量，成片用，单行绘制
    main_line2: str = ""  # 主标题第二行，9～12 汉字当量，单行绘制
    main_line1_color: str = "#FFFFFF"  # 第一行颜色，十六进制如 #FFFF00，默认白色
    main_line2_color: str = "#FFFFFF"  # 第二行颜色，十六进制如 #FFD700，默认白色
    subtitle: str = ""  # 副标题第一行，11～15 汉字当量，单行
    subtitle2: str = ""  # 副标题第二行（流量钩子），11～15 汉字当量，单行；可空
    show_summary: bool = True  # False：画面上不绘制摘要（口播在后续步骤）
    # block：整块摘要自下而上；line_uniform：方案 A，在 [入场, 成片结束] 内均分时段逐行上滑
    summary_scroll_mode: str = "line_uniform"
    background_image_path: Optional[str] = None  # 成片背景图，须为 static/ 下可访问路径
    title_font_key: Optional[str] = None  # 主标题字体预设，见 /api/list-title-fonts
    title_font_id: Optional[str] = None  # 主标题字体 id，见 config/media_fonts.yaml
    subtitle_font_id: Optional[str] = None
    summary_font_id: Optional[str] = None
    title_font_size: Optional[int] = None   # 主标题字号（px），默认 TITLE_MAIN_FONT_SIZE
    subtitle_font_size: Optional[int] = None  # 副标题字号（px）
    summary_font_size: Optional[int] = None  # 摘要字号（px），默认 44
    title_y_percent: Optional[float] = None  # 标题/副标题顶部位置，占画布高度百分比
    title_x_percent: Optional[float] = None  # 标题左边缘，占画布宽度百分比
    title_width_percent: Optional[float] = None  # 标题折行宽度，占画布宽度百分比
    subtitle_bar_color: str = "#FFEB3B"  # 副标题圆角色条底色
    subtitle_text_color: str = "#000000"  # 副标题文字颜色
    summary_y_percent: Optional[float] = None  # 摘要顶部基准位置，占画布高度百分比（会减去摘要高度）
    first_image_effect: Optional[str] = None  # GitHub页可用：side_flip_rounded，将第一张静态图做30度侧翻圆角卡片并渐进放大
    # 摘要高亮：在「标签」串中解析 #词；或直接使用下列词在摘要中匹配着色（长词优先；服务端会收束为每词≤5字）
    tags: Optional[str] = None
    summary_highlight_keywords: Optional[List[str]] = None
    template_id: Optional[str] = None  # 成片模板；空则由调用方/默认模板决定


class CreateUserVideoRequest(BaseModel):
    """创建用户自定义视频请求"""
    title: str = ""
    subtitle: str = ""
    images: List[str] = []  # JSON array string of image paths
    audio_path: str = "static/music/background.mp3"
    clip_duration: float = 3.0
    effect: str = "none"  # none/gold_sparkle/snowfall/bokeh/firefly/bubble


class UploadImagesRequest(BaseModel):
    """上传图片请求"""
    pass  # 文件上传使用Form数据，这里只是占位


class SearchImagesRequest(BaseModel):
    """网页搜图（开发用：百度图片 acjson）"""
    query: str = Field(..., min_length=1, max_length=200)
    engine: str = Field(default="baidu")
    page: int = Field(default=0, ge=0, le=50)
    page_size: int = Field(default=20, ge=1, le=60)


class ImportRemoteImageRequest(BaseModel):
    """将远程图片 URL 下载到 data/local_uploads，供选图与成片使用"""
    url: str = Field(..., min_length=8, max_length=4096)
    referer: Optional[str] = None


class RelatedImageCrawlRequest(BaseModel):
    """基于当前文章调用大模型生成搜索词，并抓取相关网页图片"""
    title: str = Field(default="", max_length=500)
    content: str = Field(default="", max_length=50000)
    source_url: str = Field(default="", max_length=4096)
    query: Optional[str] = Field(default=None, max_length=200)
    search_sources: List[str] = Field(default_factory=lambda: ["baidu", "bing", "toutiao"])
    # 每个搜索源搜索几页，而不是总共打开几页
    max_pages: int = Field(default=5, ge=1, le=10)
    # 防止多源多页时一次打开过多候选网页；前端暂不暴露
    max_crawl_pages: int = Field(default=18, ge=1, le=60)
    max_images_per_page: int = Field(default=6, ge=1, le=12)


class GenerateCoverImageRequest(BaseModel):
    """根据正文生成封面图（Seedance/火山 Ark 文生图）"""
    content: str = Field(default="", max_length=50000)
    title: str = Field(default="", max_length=500)
    prompt: Optional[str] = None  # 若填写则完全作为生图 prompt，忽略自动拼接
    extra_hint: Optional[str] = Field(default=None, max_length=500)  # 追加到自动 prompt