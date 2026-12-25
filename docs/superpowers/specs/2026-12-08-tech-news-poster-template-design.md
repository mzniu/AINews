# 海报快讯模板（tech_news_poster）设计

日期：2026-12-08
状态：待评审

## 1. 目标

仿照三条参考视频（MiniMax M4、纳米Work、阿里 HappyWan），给 AI News 新增一个渲染模板 `tech_news_poster`：
3:4 画布，爆款海报封面只闪 3 帧当平台缩略图，正文为「上标题 / 中媒体窗口 / 下居中正文」的静态版式，
只放背景音乐，不做口播与字幕。同时为该模板提供一套专属标题与正文写法，不改动现有全局标题宪法。

已确认的决定：

- 新建版式类型 `poster_news`，不改造 `chronicle_frame`。
- 画布 1080×1440（3:4）。
- 不要口播，只放 BGM，目标时长 8–16 秒。
- 标题浮夸度完全照参考；传闻必须挂「被曝 / 网传」，数字必须出自原文。

## 2. 参考拆解（依据）

参考帧存放在 `docs/superpowers/specs/assets/2026-12-08-tech-news-poster/`。

| 项 | 观察 |
|---|---|
| 规格 | 1080×1448，30fps，6.2s / 15.7s / 16.5s |
| 封面 | 海报帧只出现前 3 帧（0.1s），随后硬切正文版式；纳米Work 一条没有海报帧 |
| 正文版式 | 全程不变，只有媒体窗口内素材轮播 |
| 素材节奏 | 每段 1.5–3s 硬切，无转场；顺序：公告/帖子截图（长图滚动）→ 跑分/价格表 → 曲线图 → 演示视频 |
| 音频 | 频谱为等间隔鼓点 + 持续低音，无人声共振峰；平均响度约 −12 dB，无静音段 |
| 字幕 | 无。素材自带的烧录字幕原样保留 |

为什么有效：文字量明显超过时长可读量，观众需暂停或重看，推高完播与复播；封面帧承担点击，正文承担信息。

## 3. 视觉规格

风格基调：保留参考的信息结构与层级（多行标题逐行换处理、发光证据卡、上中下版式），视觉从「爆款海报」
调整为「高端科技」。对应关系：

| 参考做法 | 本模板做法 |
|---|---|
| 纯黑底 + 网点 | 深海军蓝底 + 54px 细网格与交点光点 + 两团低饱和蓝紫光晕 + 暗角 |
| 蓝白撕纸边 / 撕纸角 | 左上、右下两道「电光蓝→冰蓝」渐变斜向光带 + 一条细高光线 |
| 柠檬黄笔刷条 | 香槟金渐变平行四边形条，顶边 2px 高光，柔和投影 |
| 洋红强调词 + 笔刷下划线 | 冰蓝→紫罗兰渐变字 + 外发光，下方同色渐变细线 |
| 蓝色斜切条 | 电光蓝渐变平行四边形条，顶边高光 |
| 霓虹蓝粗描边卡片 | 玻璃面板卡片，3px 冰蓝→紫罗兰渐变描边 + 柔光，左上角来源标签胶囊 |
| 斜体超粗字 | 阿里妈妈数黑体正体（不斜切），英文标签用 Space Grotesk |
| `TECH NEWS` 角标 | `▪ AI NEWS │ 日期` 细标签；封面左下 `TECH BRIEF / NO.xxx` 期号 |

效果样张（MiniMax 素材，PIL 原型）：`assets/2026-12-08-tech-news-poster/mock-cover.png`、
`mock-body.png`；原型脚本 `agent-tools/poster_mock/mock.py`。

### 3.1 色板

| 名称 | 值 | 用途 |
|---|---|---|
| ink | `#060912` | 背景 |
| blue_a / blue_b | `#1E40FF` → `#2E8CFF` | 蓝色标题条、光带起点、光晕 |
| ice | `#5CE1FF` | 光带终点、角标、正文数字高亮、标签 |
| violet | `#7C5CFF` | 强调词渐变终点、卡片描边终点、左上光晕 |
| gold_a / gold_b | `#FFDE80` → `#EEB040` | 金色标题条；封面数字与尾词用 gold_a |
| title_gold | `#FFD166` | 正文版式标题的金色行、正文转折词 |
| text | `#F0F4FA` | 主白字 |
| body_text | `#DEE6F2` | 正文 |
| muted | `#8A98B0` | 日期、期号、来源标签 |

### 3.2 字体（已下载并注册）

| font_id | 文件 | 用途 | 许可 |
|---|---|---|---|
| `poster_display` | `static/fonts/media/AlimamaShuHeiTi-Bold.ttf` | 封面大字、正文版式标题 | 阿里巴巴免费商用 |
| `space_grotesk` | `static/fonts/media/SpaceGrotesk-Variable.ttf` | AI NEWS、日期、期号、来源标签 | SIL OFL |
| `noto_sans_sc` | 内置 | 正文 | SIL OFL |

缺 `poster_display` 时回退 `noto_sans_sc_bold`；缺 `space_grotesk` 时回退 `noto_sans_sc_bold`。

### 3.3 封面（1080×1440，PIL 渲染）

自上而下：

1. 背景：见上表；光带为程序绘制，不依赖 PNG。
2. 顶部居中标签 `▪ AI NEWS │ 2026.12.08`（`chrome.badge`，默认开）。左下期号 `TECH BRIEF / NO.xxx`
   （`chrome.issue_label`，默认开，编号取当日发布序号，取不到则不显示编号）。
3. 标题区 y 8%–42%，3–4 行，居中，字号在 72–112px 内按行宽自适应（最大行宽 88%）：
   - `hook`：text 白字，柔和黑色投影，无底条。
   - `subject`：金色条打底，深色字 `#0E101A`。
   - `number`：白字，行内数字与单位为 gold_a；强调词为冰蓝→紫罗兰渐变字加外发光，下方渐变细线（6px）。
   - `result`：蓝色条打底，白字；强调词为 gold_a。字号为其他行的约 0.85 倍。
4. 证据卡 y 48.5%–86%，x 5%–95%，圆角 26px，玻璃面板底 `rgba(10,16,32,0.92)`，渐变描边加柔光；
   卡内图片 `contain` 不裁切；左上角来源胶囊，如 `OFFICIAL · MiniMax`、`SOURCE · X`（取素材来源域名或品牌）。

强调词只出现一次，落在 `number` 或 `result` 行，必须是该行的连续子串。

### 3.4 正文版式（1080×1440，Remotion 合成 `PosterNewsVideo`）

| 区块 | 位置 | 规格 |
|---|---|---|
| 背景 | 全屏 | 与封面同款，光晕强度减半；顶部同款 AI NEWS 标签；不显示期号 |
| 标题 | y 8% 起，居中，宽 90% | 3–4 行，`poster_display` 40–50px 自适应，行距 74px；4 行时前 2 行 title_gold，3 行时第 1 行 title_gold，其余 text |
| 媒体窗口 | x 4%–96%，y 33%–70.5%（约 16:9） | 深色底 `#080C16`，1px `#3C5A96` 细框；左上、右下 4px ice L 形角标，边长 36px；窗口右上方 muted 来源标签，如 `SOURCE · BENCHMARK` |
| 正文 | y 72.5% 起，居中，宽 90% | 7–8 行，30px，行距 46px，body_text；数字片段为 ice，转折词为 title_gold；静态 |

媒体窗口内素材规则：

- 普通图片：`contain` 居中，不做 Ken Burns（参考是静态的）。
- 长截图（高宽比 ≥ 1.6）：按窗口宽度缩放，在该段时长内从顶部匀速向下滚动到底。
- 视频素材：静音播放，`cover` 填充。
- 段间硬切，无转场。
- 排序：截图类在前，图表类居中，视频类在后（复用现有图片评分里的类型标签；无标签时保持原顺序）。

### 3.5 时间线

```
0 – 3 帧         封面海报（cover_intro_frames: 3）
3 帧 – 结束      正文版式，媒体窗口按 clip_durations 轮播
```

| 素材数 | 每段时长（秒） |
|---|---|
| 1 | 6.0 |
| 2 | 3.5, 3.5 |
| 3 | 3.0 × 3 |
| 4 | 3.0 × 4 |
| 5 | 3.0 × 5 |
| ≥6 | 2.5 |

总时长下限 8s（素材不足时最后一段补足）。BGM 从 `static/music` 随机选，整体响度归一到约 −14 LUFS，
片尾 0.3s 淡出。不生成 TTS、不生成字幕。

## 4. 文案规格（`copy_profile: poster_hype`）

### 4.1 运行方式

现有 `generate_content` 照常运行（short_title、tags、first_comment 等发布字段不变）。当模板声明
`copy_profile: poster_hype` 时，在其后追加一次「海报改写」调用，输入为原文标题、正文与已生成的基础文案，
输出写入草稿的 `poster_copy` 字段。改写提示词放在 `config/content_prompts.yaml` 的新块 `poster_hype` 下，
与 `title` 宪法分离，互不覆盖。

### 4.2 输出 JSON

```json
{
  "cover_lines": [
    {"text": "国产AI扔出重磅炸弹！", "role": "hook"},
    {"text": "MiniMax祭出", "role": "subject"},
    {"text": "2.74万亿参数开源巨兽M4！", "role": "number"},
    {"text": "多项评测登顶开源第一！", "role": "result"}
  ],
  "cover_emphasis": "M4！",
  "title_lines": [
    "国产AI扔出重磅炸弹！",
    "MiniMax祭出2.74万亿参数开源巨兽M4！",
    "多项评测登顶开源第一",
    "国产算力再破天花板"
  ],
  "body_lines": [
    "国产AI再迎重大突破！",
    "MiniMax正式发布开源旗舰M4",
    "拥有2.74万亿总参数、660亿激活参数",
    "支持百万Token上下文及原生多模态能力",
    "多项编程评测斩获开源第一",
    "更重磅的是",
    "M4已适配华为昇腾950DT和阿里平头哥真武M890",
    "展现出国产算力运行超大规模旗舰模型的技术潜力！"
  ],
  "publish_caption": "开源大模型排行榜又刷新了！MiniMax M4正式入场，这次不仅把模型规模推向近3万亿参数，还在国产芯片上实现高效推理。中国AI正在走出一条属于自己的技术路线！ #MiniMax #M4 #开源大模型"
}
```

### 4.3 写法规则（写进提示词）

封面 `cover_lines`（3–4 行，每行 ≤ 11 汉字当量）：

1. `hook` 定调钩子：情绪判断或新闻由头，如「国产AI扔出重磅炸弹！」「干翻剪映！」「阿里新模型HappyWan上线！」。
2. `subject` 主体 + 强动词，句末不加标点，逼读者读下一行，如「MiniMax祭出」「火山引擎被曝要求」。
3. `number` 具体数字 + 升格名词，如「2.74万亿参数开源巨兽M4！」「20多家平台二选一！」。
4. `result`（可选）结果 / 排名 / 价值，如「多项评测登顶开源第一！」「零基础全自动出片！」。

片内 `title_lines`（3–4 行，每行 ≤ 18 汉字当量）：与封面同一句话，但合并为长行，可加一句升华收尾
（如「国产算力再破天花板」）。

正文 `body_lines`（7–8 行，每行 10–22 汉字当量）：开场判断句（带！）→ 谁发布了什么 → 两条关键数据或功能 →
转折词（「更重磅的是」「甚至」）→ 意义升华，或「网友：……？」收尾。不加「小牛说：」前缀。

发布文案 `publish_caption`（60–140 字）：趋势钩子！+ 主体与事件！+ 事实细节（数字、功能列举）+ 价值句！+ 3 个话题。

词库与手法：

- 强动词：扔出、祭出、掀起、干翻、登顶、狙击、再破、炸场、被曝。
- 名词升格：模型→巨兽 / 旗舰，发布→重磅炸弹，竞争→二选一 / 对线，门槛低→零基础。
- 三选一叙事框架：国产崛起 / 巨头对线 / 零门槛人人可用。
- 每条至少一个具体数字。

### 4.4 事实与合规护栏

- `cover_lines`、`title_lines`、`body_lines` 中出现的每个数字（含单位换算前的原值）必须能在原文中找到，
  复用 `services/copy_agent/fact_gate.py` 校验；不通过则重试一次，仍不通过则走 4.5 回退。
- 原文为传闻、爆料、未证实消息时，`subject` 或 `number` 行必须含「被曝」「网传」「曝」之一。
- 「第一」「登顶」「最」只在原文有对应排名或评测依据时使用。
- 改写调用走 `invoke_json_llm_with_compliance`，沿用现有禁限词约束。

### 4.5 失败回退

改写失败或校验不通过时不阻塞渲染：`title_lines` 取 `main_line1`、`main_line2`、`sub_title`、`sub_title2`
中非空者；`cover_lines` 由同样四行按 hook/subject/number/result 顺序映射；`body_lines` 由 `summary`
去掉「小牛说：」后按标点断行；`cover_emphasis` 取 `highlight_keywords` 中第一个出现在封面行里的词。
记录 warning 并在草稿上标记 `poster_copy_fallback: true`。

### 4.6 归一化

- 行数截断到上限，超长行按标点或空格拆分后再截断。
- `cover_emphasis` 不是某行连续子串时置空。
- `role` 缺失时按行序补齐 hook → subject → number → result。

## 5. 模板配置

`config/render_templates.yaml` 新增：

```yaml
  - id: tech_news_poster
    label: 海报快讯（3:4）
    builtin: true
    layout_kind: poster_news
    copy_profile: poster_hype
    canvas: {width: 1080, height: 1440, fps: 30}
    background_image: static/imgs/templates/poster_news/bg.png
    palette: {ink: "#060912", blue_a: "#1E40FF", blue_b: "#2E8CFF", ice: "#5CE1FF",
              violet: "#7C5CFF", gold_a: "#FFDE80", gold_b: "#EEB040", title_gold: "#FFD166",
              text: "#F0F4FA", body_text: "#DEE6F2", muted: "#8A98B0"}
    chrome: {badge: "AI NEWS", issue_label: "TECH BRIEF"}
    typography:
      cover_font_id: poster_display
      title_font_id: poster_display
      label_font_id: space_grotesk
      summary_font_id: noto_sans_sc
      title_font_size: 50
      title_font_min_size: 40
      summary_font_size: 30
    layout:
      title_top_percent: 8
      card_top_percent: 33
      card_bottom_percent: 70.5
      card_left_percent: 4
      card_right_percent: 96
      body_top_percent: 72.5
      text_width_percent: 90
    video:
      voiceover: false
      subtitles: false
      max_selected_images: 6
      min_selected_images: 2
      random_bgm: true
      bgm_dir: static/music
      prepend_cover_intro: true
      cover_intro_frames: 3
      min_total_sec: 8
      long_image_scroll_ratio: 1.6
      clip_durations_by_count:
        1: [6.0]
        2: [3.5, 3.5]
        3: [3.0, 3.0, 3.0]
        4: [3.0, 3.0, 3.0, 3.0]
        5: [3.0, 3.0, 3.0, 3.0, 3.0]
      clip_sec_when_at_least: {count: 6, sec: 2.5}
      fallback_clip_sec: 2.5
    cover:
      enabled: true
      width: 1080
      height: 1440
```

## 6. 代码改动

| 文件 | 改动 |
|---|---|
| `services/ingestion/render_templates.py` | `KNOWN_LAYOUT_KINDS` 加 `poster_news` |
| `services/ingestion/render_template_schema.py` | 新键的注释与校验（palette、chrome.badge、layout、video.voiceover 等） |
| `services/ingestion/poster_render.py`（新） | PIL 封面渲染与预览静帧；字号自适应、行处理、强调词 |
| `services/ingestion/poster_copy.py`（新） | 海报改写调用、归一化、事实校验、回退 |
| `services/ingestion/cover_render_service.py` | 按 `layout_kind == "poster_news"` 分派到 `poster_render` |
| `services/ingestion/remotion_render_service.py` | `_composition_for_layout` 加 `PosterNewsVideo`；新增 `_build_poster_props` |
| `services/ingestion/video_render_service.py` | `poster_news` 分派 |
| `services/ingestion/template_preview.py` | `poster_news` 预览（封面 + 正文静帧） |
| `services/ingestion/media_pipeline.py` | `copy_profile == poster_hype` 时追加改写；`video.voiceover: false` 时跳过 TTS |
| `config/content_prompts.yaml` | 新增 `poster_hype` 提示词块 |
| `config/media_fonts.yaml`、`static/fonts/media/` | 已完成：注册 `poster_display`、`space_grotesk` |
| `remotion/src/compositions/PosterNewsVideo.tsx`（新） | 正文版式合成：标题、媒体窗口、正文、长图滚动 |
| `remotion/src/Root.tsx` | 注册 `PosterNewsVideo` |
| `static/imgs/templates/poster_news/` | `bg.png`（网格、光晕、光带、暗角预合成，供 Remotion 正文版式用）；封面由 PIL 现场绘制 |

## 7. 测试

- 模板加载：`tech_news_poster` 可被 `get_render_template` 取到，`layout_kind` 通过校验。
- `poster_copy` 归一化：行数与长度截断、`role` 补齐、强调词非子串时置空。
- 事实校验：改写结果含原文没有的数字时触发重试与回退。
- 回退路径：LLM 抛错时由基础文案生成完整 `poster_copy` 且标记 fallback。
- 封面渲染：输出 1080×1440，四种 role 均可渲染，缺 `poster_display` 字体时回退不报错。
- 时长计算：各素材数下总时长符合表格，且不低于 8s。
- Remotion 冒烟：`PosterNewsVideo` 用固定 props 渲染 1 秒成功。
- 人工验收：同一条 MiniMax 新闻渲染结果与参考帧并排比对版式位置与配色。

## 8. 不做

- 草稿编辑页内对 `poster_copy` 的可视化编辑（先通过现有草稿 JSON 修改）。
- 9:16 版本。
- 口播、字幕、卡点剪辑（素材切点不对齐鼓点）。
- AI 生图封面。
