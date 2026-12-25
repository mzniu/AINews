# 精品视频：DSH 原生 Tool（每 Skill 一工具）

> 日期：2026-10-22\
> 状态：工具清单仍有效，调用方改为自媒体 Agent。桌面安装包自动启用（`bundle-resources/dsh` + `--patch` 原生 Tool）。独立精品视频页面的入口条款见 [2026-11-14 自媒体 Agent](2026-11-13-media-agent-design.md)。\
> 依赖：DeepSeek Harness ≥ 0.2.2rc2、`deepseek-harness-sdk`、自建 profile `ainews-premium`

## 目标

把精品导演从「`pwsh` + `drafts/actions.json` 文件约定」升级为 **DSH 原生 `tool-call`**，对话体验接近 Cursor：模型直接调用 `reply_to_user`、`update_plan`、`premium_narrate` 等，而不是靠 shell 写 JSON。

**不变原则**（延续 2026-10-20 设计）：

- 配音、唇形、Remotion、ffmpeg 仍在 **AINews Python** 执行，不写进 DSH 系统提示里的 shell 命令名。
- `plan.json` 采纳前仍走 `validate_plan` + `audit_tool_paths`。
- 用户聊天原句不硬编码映射技能；由模型通过 tool 决定。

## 架构

```text
用户 → POST /messages → handle_text
                          ├─ 准备 workspace（material、token、catalog 降级说明）
                          ├─ DeepSeekHarness(profile=ainews-premium|sdk-minimal)
                          │     └─ Node 插件：defineTool → 写文件 或 HTTP 桥
                          ├─ _accept_plan（校验采纳，无程序化改 plan）
                          └─ run_production（读 actions 或 tool 队列）
```

### 两层「技能」

| 层 | 位置 | 职责 |
|----|------|------|
| **DSH 插件** | `desktop/dsh-plugins/ainews-premium/` | 模型可见的 tool 名、参数 schema、`execute` |
| **AINews 执行器** | `services/premium_video/skills.py` | 数据库、TTS、出片（与现网相同） |

### 桥接方式

1. **一期（文件）**：`reply_to_user`、`read_plan`、`update_plan`、`list_material_images`、`enqueue_skills` 只在 `cwd`（导演 workspace）读写 `drafts/*`。
2. **二期（HTTP）**：`premium_narrate`、`premium_render`、`premium_describe_images`、`premium_studio`、`premium_remotion_add` 在 tool `execute` 里 `POST` 到本机 FastAPI（见 `dsh_bridge.py`），Header `X-Premium-Dsh-Token` 与 workspace 内 `.premium-dsh-token` 一致。

长任务：HTTP 同步等待完成后返回摘要（与现 `run_production` 一致）；后续可改为异步 + 轮询。

## Profile 安装位置

| 项 | 路径 |
|----|------|
| 插件源码 | `desktop/dsh-plugins/ainews-premium/` |
| 用户/任务 DSH_HOME | `{workspace}/session`（现 `dsh_runner`）或共享 `%APPDATA%/AINews/dsh-premium`（可选） |
| Profile 名 | `ainews-premium` |
| 安装命令 | `desktop/scripts/setup-premium-dsh-profile.ps1` → `dsh plugin --profile ainews-premium add file:...` |

环境变量（可选）：

- `PREMIUM_DSH_PROFILE`：强制 profile 名；未设置时若存在 `bundle-resources/dsh` 则自动 `ainews-premium`

## Tool 清单

### 一期（文件，已实现骨架）

| Tool | 作用 |
|------|------|
| `reply_to_user` | 写 `drafts/reply.txt`（用户可见回复） |
| `read_plan` | 读 `drafts/plan.json` |
| `update_plan` | 写完整 `drafts/plan.json` |
| `list_material_images` | 读 `material/images/index.json` |
| `enqueue_skills` | 写 `drafts/actions.json`（兼容现有 `parse_actions`） |

### 二期（HTTP，Python 路由已骨架）

| Tool | 对应 skill |
|------|------------|
| `premium_narrate` | `narrate` |
| `premium_render` | `render` |
| `premium_describe_images` | `describe_images` |
| `premium_avatar` | `avatar` |
| `premium_studio` | `studio` |
| `premium_remotion_add` | `remotion_add` |
| `premium_open_article` | `open_article`（改 materials 需 session） |

材料类 skill 必须带 `job_id`，在 `handle_text` 开始时写入 `drafts/job.json` + token。

## 对话与 Session

**现状**：每轮 `tempfile.mkdtemp(premium-{job_id}-*)`，无跨轮 DSH 记忆。

**三期（建议）**：`DSH_HOME` / session 按 `job_id` 持久化到 `%APPDATA%/AINews/premium-director/{job_id}`，`session_id` 固定为 `premium-{job_id}`，多轮共享 transcript。

本规格一期不改变 workspace 生命周期，仅换 tool 面。

## 迁移策略

1. 默认仍 `sdk-minimal` + `catalog.md` + `actions.json`。
2. 安装 profile 后设 `PREMIUM_DSH_PROFILE=ainews-premium`，提示词精简为「用 tool，不要 pwsh 写 actions」。
3. `turns.py` 在 workspace 写 `skills/native_tools.md` 说明 tool 名。
4. 不保留程序化改 plan 或合成聊天兜底；仅展示导演 tool / reply.txt 与采纳结果。

## 测试

- 单元：`dsh_bridge.invoke_skill_action`（mock session）
- 集成：未装 Node 插件时 profile 回退 `sdk-minimal`
- 手工：`setup-premium-dsh-profile.ps1` 后跑一条「6–10 张配图」对话

## 非目标（本期）

- 不把 DSH 嵌入 Tauri 前端进程
- 不替换 `/agree` 按钮流程
- 不在 tool 里直接启动 `npx remotion`（仍走 Python）
