# 出片工程 · Agent 自主制作指南

每个精品任务都有**独立可写**的出片工程：`workspace/video-project`（联到本机数据目录，改动能保留到下次对话）。

## 推荐工作流

1. **看素材**：`open_article` / `describe_images`，在 `drafts/plan.json` 写口播与镜头。
2. **配音**：`narrate`（及必要的 `avatar`）。
3. **增强画面**（可选）：
   - `remotion_add` 安装扩展，例如 `@remotion/transitions`、`@remotion/captions`（需网络与 Node 环境）。
   - 在 `workspace/video-project/src/compositions/` 改或新建 Composition；用 `spring` / `interpolate` / `TransitionSeries` 等（见官方文档 https://www.remotion.dev/docs/ ）。
4. **预览**：`studio` 技能 → 对话里会给 `http://127.0.0.1:xxxx`；在浏览器里看时间轴与画面。
5. **出片**：
   - **默认**：`render` 技能，用 `NarratedCut` + 当前 plan（`template_id`、`visual.animation` 等）。
   - **自定义**：在 `plan.json` 增加：
     ```json
     "render": {
       "composition": "你的CompositionId",
       "props_path": "drafts/render-props.json"
     }
     ```
     把 props 写在 `workspace/drafts/render-props.json`（会同步进工程），再 `render`。

## 安装扩展（`remotion_add`）

`drafts/actions.json` 示例：

```json
{"actions": [{"skill": "remotion_add", "package": "@remotion/transitions"}]}
```

常用扩展（按需安装，不要一次全装）：

| 包 | 用途 |
|----|------|
| `@remotion/transitions` | 镜头转场（slide、fade、wipe + spring 时间曲线） |
| `@remotion/captions` | TikTok 式字幕、逐词高亮 |
| `@remotion/lottie` | Lottie 动效贴纸 |
| `@remotion/media` | 新版音视频组件（若工程尚未使用） |

安装后在 Composition 里 `import`，改完用 `studio` 预览，满意再 `render`。

## 写 Composition 的要点

详细规则在同目录的 `motion_markup.md`、`caption_pages.md`、`docs_lookup.md`。摘要：

- 动画用 `useCurrentFrame()` + `interpolate()` / `spring()`，**不要**依赖 CSS `animation` / Tailwind 动画类。
- 资源放 `public/`，用 `staticFile()` 引用；本任务配音与配图出片时会 staged 到 `public/runtime/premium/`。
- 多镜头用 `<Sequence>` 或 `TransitionSeries`；转场时长会重叠，注意总时长。
- 新 Composition 要注册进 `src/index.ts`，再在 Studio 里选中预览。

## 和计划字段的分工

| 方式 | 谁决定 | 适合 |
|------|--------|------|
| `visual.animation` + 默认 `render` | 导演只改 plan | 快讯竖屏、口播+配图 |
| 改 `workspace/video-project` + `plan.render` | 导演改代码与 props | 转场、特效字幕、全新版式 |

## 不要做的事

- 不要把用户机器上的绝对路径写进 plan 或 props。
- 不要删除工程里的 `src/index.ts`（注册入口）。
- 未预览就不要让用户反复全片渲染；先 `studio` 再 `render`。

## 关于 Remotion 仓库里的 `docs/SKILL.md`

那是给 **Remotion 贡献者本地起文档站** 用的，不是给成片导演的。本文件 + `visual_effects.md` + `catalog.md` 才是精品导演的技能说明。
