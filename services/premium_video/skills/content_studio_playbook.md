# 内容工作室路由（第一层）

精品任务按「调研 → 角度 → 剧本/口播 → 多平台文案 → 标题与封面 → 出片 → 发布」走，不换引擎。动笔前先读本说明，再读专项 skill。

**路线不确定时**：调用只读工具 `premium_studio_suggest`（或技能 `studio_suggest`）。返回 `phase`、`suggested_actions` 与 `next`；**不会自动 enqueue**。按 `next.tool` 自行调用下一步。

## 0. 何时进入这条链

- 用户要成片、要发多平台、或要写口播/文案时。
- 闲聊、只改设置、只问路径时不要跑全流程。

## 1. 深度调研（对标 skill 02）

在 **写 plan 或改口播实质内容** 之前：

1. 确认 `material` 里已有入口正文；不够就 `open_article` / `open_related`。
2. 要对照叙事或补事实：`find_related` / `search_images`（画面描述，不是口播关键词）。
3. 调研结论写进 **reply**，并影响 `plan.meta.route`（见 `production_routes.md`），不要另编选题。

**完成标准**：口播里的判断能在已装入正文里找到依据；数字可核对。

视频号（`plan.meta.platform = wechat_channels`）在写剧本前先写 `plan.meta.angle`，规则见 `channels_playbook.md`。`impact` 必须有 `source_quote`，否则改成「这事值得留意的一点」。

## 2. 剧本化口播（对标 skill 12）

剧本不是另起文稿，而是 **plan + channels**：

| 层 | 落点 |
| --- | --- |
| 一句话立场 | `plan.title` 或第一句 hook |
| 分场 | `chapters` + `lines`，一章一事 |
| 分镜 | 每句 `visual`；视频号 `channels.segments` 各写 `visual` + `dialogue` |
| 结尾 | `channels.cta` 用 `plan.meta.forward_reason`；`share_line` 写在口播后段 |

写 channels 前先定 plan 口播。见 `viral_writer.md`、`cover_hook.md`。

## 3. 多场景文案（对标 skill 04–06）

- 通读 `viral_writer.md`。
- 分四次交稿：`premium_write_wechat`、`premium_write_xiaohongshu`、`premium_write_channels`、`premium_write_image_prompts`。
- 公众号要卡兹克长文口吻时：先读 `khazix_wechat.md`，交稿时 `wechat.style` 设为 `khazix`（程序会做去 AI 味软处理，篇幅仍由你写足）。
- 路线：默认 A；机制/科普升 B；纯配图故事 E。见 `production_routes.md`。

## 4. 爆款标题（对标 skill 08）

文案落盘后，程序会生成 **`plan.content_studio.title_suggestions`**。导演在 reply 里可推荐 1–2 条给用户；发布时用 `publish_copy` 或 `create_publish` 字段。

规则：各平台字数见 `config/publishing_platforms.yaml`；不写原文没有的金额与极限词。

## 5. 封面与卡片 brief（对标 skill 09）

归藏等外部封面工具 **不替代** Remotion 片头，只产 **发布用静态封面 brief**：

- 全稿落盘后自动生成 `premium-videos/{job}/cover/`（见 `guizang_cover.md`）。
- 侧栏「内容工作室」可查看标题建议与封面 brief；用户用 Cursor 装归藏 skill 时可按 brief 出图。

## 6. 去 AI 味（对标 skill 07）

`save_viral_copy` 成功后对公众号/小红书正文做 **规则人性化**（去书面连接词、常见 AI 套话）。不能替代事实核对；数字仍以正文为准。

## 7. 出片与发布

- 配音 → 可选 avatar → `render` → `review_frames`（至少一轮）。
- 成片后：`publish_copy` 按平台生成标题/摘要/标签；用户要求再 `create_publish`。

## 8. 播客外延（对标 skill 01，可选）

用户只要音频、不要画面时：`export_podcast`（参数 `title` 可选）。产物在 `premium-videos/{job}/podcast/`，不创建发布任务。

## 不推荐

- **爽文小说（skill 11）**：资讯任务禁用，避免虚构叙事污染 plan。

## 相关文件

| 主题 | skill |
| --- | --- |
| 多平台写作 | `viral_writer.md` |
| 卡兹克公众号 | `khazix_wechat.md` |
| 归藏封面 brief | `guizang_cover.md` |
| 发布字段 | `publish_copy`（程序） |
| 句间动画 | `motion_clip.md` |