# 精品竖屏 · 画面与动效（给导演用）

这份说明只描述**计划里能写出来的字段**和**出片时会生效的能力**。不要改 remotion 源码，不要写本机路径；真正执行仍通过 `render` 技能。

## 和快讯模板的关系

- 没写 `template_id` 时，出片用内置快讯竖屏 `flash_news_portrait`（整图 contain、模板背景、底部口播字幕）。
- 要换整体风格时写 `template_id`（须是程序里已有的竖屏模板 id）。
- 可选 `title`：片头短标题。

## 现在就能用的特效技能

这些由成片合成直接绘制，适合快速改计划。技能不够时，用 `read_text_file` / `write_text_file` 直接改 `video-project/src` 里的 Remotion 代码，再 `render`。

| 技能 | 参数 | 作用 |
|------|------|------|
| `set_transition` | `style`: fade、slide、wipe、none；可选 `line_id` | 这一句进来时的转场 |
| `set_look` | `style`: vignette、glow、grain、none；可选 `line_id` | 只加在配图上 |
| `set_hold` | `style`: still、push_in、drift_up；可选 `line_id` | 入场之后继续缓慢推进或上移 |
| `set_shine` | `enabled`；可选 `line_id` | 配图上扫一道光 |
| `pop_number` | `enabled`；可选 `line_id` | 数据卡数字从下方弹入 |
| `set_captions` | `mode`: sentence、words、off | 整句字幕、逐词高亮，或关掉字幕 |
| `set_caption_plate` | `style`: none、bar | 字幕底下的一条底衬 |
| `set_template` | `template_id` | 换背景。纯蓝是 `flash_news_portrait`。星空用 `flash_news_violet`，网格用 `chronicle_archive_tech_blue` |

不写这些字段时，成片保持原来的硬切和整句字幕。

## 每一句配图（`visual.type` = `image`）

| 字段 | 作用 |
|------|------|
| `image_id` | 配图 id（须来自 material/images） |
| `reason` | 给用户看的选图理由（必填，写清画面与口播的对应） |
| `animation` | 入场动效，见下表；不写则按镜头序号轮换 |

### 当前支持的 `visual.animation`

`zoom_in`、`zoom_out`、`unfold`、`scroll_up`、`slide_left`、`slide_right`、`fade_in`、`drop_bounce`

**华美感建议（按内容选，不要全片同一种）：**

- 开场 / 重磅一句：`zoom_in` 或 `drop_bounce`
- 数据、截图、表格：`slide_left` / `slide_right`，让观众视线横向扫过
- 长图、纵向信息：`scroll_up` 或 `unfold`
- 收尾、协议、引用：`fade_in`
- 对比、转折：`zoom_out`

数据卡（`visual.type` = `card`）用 `text` + `value`，适合数字金句；动效由模板统一处理。

## Remotion 文档里值得借鉴、我们尚未接进计划的能力

以下在 [Remotion 文档](https://www.remotion.dev/docs/) 中有完整说明；**导演不要凭空写进 plan**，除非产品已宣布支持。可作为和用户讨论「以后可以加什么」的参考：

| 能力 | 文档方向 | 对精品片的潜在价值 |
|------|----------|-------------------|
| 镜头转场 | [Transitions](https://www.remotion.dev/transitions)（`TransitionSeries` + slide/fade/wipe） | 句与句之间硬切变柔和，更「成片感」 |
| 弹簧动效 | [spring()](https://www.remotion.dev/docs/spring) / [interpolate](https://www.remotion.dev/docs/interpolate) | 比固定 easing 更自然的标题、数字弹出 |
| 字幕高亮 | [@remotion/captions](https://www.remotion.dev/docs/captions/displaying) + TikTok 分页 | 口播逐词高亮（需时间轴字级数据） |
| 画面特效 | `@remotion/effects`（glow、vignette、blur 等） | 强调主体、电影感边缘暗角 |
| 轻量装饰 | [@remotion/lottie](https://www.remotion.dev/docs/lottie) | 角标、加载条、品牌动效（须可控素材） |
| 背景乐 | 模板 `bgm` + 音量包络 | 快讯管线已有；精品口播目前是配音为主 |

工程侧若接入上表能力，会**先扩展 plan / props 字段**，再在 `skills/catalog.md` 里写明；导演只填已文档化的字段。

## 导演工作流提醒

1. 先 `describe_images`（缺说明的图），再选 `image_id` + `reason` + `animation`。
2. 改画面意图时改 `drafts/plan.json`，用自然语言在 `drafts/reply.txt` 向用户解释。
3. 满意后 `narrate` →（有出镜再 `avatar`）→ `render`。

## 官方 Agent Skills 说明

Remotion 仓库里的 [`.agents/skills/docs/SKILL.md`](https://github.com/remotion-dev/remotion/blob/main/.agents/skills/docs/SKILL.md) 是给**贡献者本地起 Docusaurus 文档站**用的，不是给成片导演用的。

若要在 Cursor 里查 Remotion API，可参考他们公开发布的 [remotion-best-practices](https://github.com/remotion-dev/remotion/tree/main/packages/skills/skills/remotion-best-practices) / [remotion-markup](https://github.com/remotion-dev/remotion/tree/main/packages/skills/skills/remotion-markup)（面向改 Remotion 项目源码 + Studio 预览）。**AINews 精品导演**应读本文件 + `catalog.md`，通过计划字段驱动出片，而不是在作业区里新建 Composition。
