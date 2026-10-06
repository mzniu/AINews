# AINews 桌面客户端自更新：架构设计

> 日期：2026-10-01  
> 范围：Tauri 2 桌面壳 · **UpdateService** 网关（`update.jiamenkou.online`）· NSIS 整包升级 · **在线登录前提**  
> 状态：**v0.2 — 首席架构师审阅修订版**  
> 审阅人：首席架构师 Agent  
> 关联：  
> - `docs/superpowers/specs/2026-09-04-desktop-cloud-subscription-design.md`  
> - `docs/superpowers/specs/2026-10-01-desktop-online-login-distribution-errata.md`

### 修订历史

| 版本 | 日期 | 摘要 |
|------|------|------|
| v0.1 | 2026-10-01 | 初稿：UpdateService + Tauri plugin-updater + 登录前强更 |
| **v0.2** | **2026-10-01** | **首席架构师审阅合入：UpdateGate、bootstrap 旁路、NSIS 判定、P0 门禁** |

---

## 0. 审阅结论摘要

| 项 | 结论 |
|----|------|
| 总体评价 | **有条件批准（Conditional Approve）** — 方向正确；P1 前须闭合 Blocking #1–#5 |
| 架构方向 | UpdateService 作 **Distribution Control Plane**；客户端 **不**自研下载/验签/安装 |
| 身份与更新 | **解耦**：UserCenter = Identity；UpdateService = 版本/灰度/强更；共用 `app_id` = `app_ai_news` |
| 产品前提 | **须在线登录**；与 desktop-cloud §1.4 #6 边界见 **errata**（宽限 ≠ 免登录/免 UpdateGate） |
| 交付物 | NSIS `*-setup.exe` 为唯一自动升级 artifact；portable/SFX 构建 **禁止** 注册 UpdateService |
| 前置门禁 | P0：204 集成测 + signing + dogfood release；P1：**UpdateGate** 覆盖 **全部** 进主界面路径 |

---

## 1. 背景

### 1.1 业务目标

1. 已安装用户可在 **联网 + 已登录** 前提下收到新版本提示并 **一键升级**，减少手动下载安装包。
2. 运营侧支持 **灰度发布**（按设备 ID 百分比）、**强制升级**、**最低支持版本**（淘汰不安全/不兼容客户端）。
3. 与现有 **jiamenkou.online** 服务族一致：Auth（UserCenter）与 Update（UpdateService）分工明确。

### 1.2 外部服务：UpdateService

- 文档 / OpenAPI：`https://update.jiamenkou.online/docs`（`openapi.json` 可拉取）
- 健康检查：`GET /health` → `{"status":"ok","database":"ok"}`

**客户端检查更新**

```http
GET /v1/update/{app_id}/{channel}/{platform}-{arch}/{current_version}
X-Device-Id: <stable-uuid>
```

| 响应 | 含义 |
|------|------|
| **200** + `UpdateManifest` | 有新版本且设备命中灰度/白名单 |
| **204** | 已最新、未命中灰度、或未知 channel（204 故意不泄露 channel 注册表） |
| **400** | 参数无效（如缺/坏 `X-Device-Id`） |

**客户端映射**：HTTP **204** 须映射为 **`NoUpdate`（非致命错误）** — P0 集成测门禁（见 §10）。

**UpdateManifest**（与 `@tauri-apps/plugin-updater` 对齐，字段 **snake_case**，不得改 camelCase）：

| 字段 | 说明 |
|------|------|
| `version` | Semver |
| `url` | 安装包 HTTPS URL |
| `signature` | minisign 完整 `.sig` 内容（`TAURI_SIGNING_PRIVATE_KEY` 产出） |
| `notes` | Release notes（Markdown/纯文本） |
| `pub_date` | ISO 8601 |
| `force_update` | true → 不可 dismiss |
| `min_supported_version` | 若当前版本 ≤ 此值，服务端将 `force_update` 视为 true |

**客户端强更判定（本地 MUST）**

```text
effective_force = manifest.force_update
  OR (min_supported_version 存在且 current_version <= min_supported_version)
```

**管理面（CI/CD）**

- `POST /v1/admin/releases`（Bearer）注册版本；`download_url` 须在 CDN 域名白名单内。
- 字段：`app_id`, `channel_name`, `version`, `platform`, `arch`, `download_url`, `signature`, `notes`, `rollout_percentage`, `force_update`, `min_supported_version`, `is_active`.

### 1.3 现有代码库相关现状

| 已有 | 缺口 |
|------|------|
| Tauri 2 + NSIS（`tauri.conf.json` `targets: ["nsis"]`） | 未集成 `tauri-plugin-updater` |
| `installer-hooks.nsh`：升级前杀进程、装后 `repair-installed-pyvenv.ps1` | 未配置 `TAURI_SIGNING_*` / `createUpdaterArtifacts` |
| 版本：`CARGO_PKG_VERSION` / `tauri.conf.json` / `config/app_version.txt` | 无发布到 UpdateService 的 CI 步骤 |
| UserCenter：`app_ai_news`（`desktop/src-tauri/src/auth/`） | 无 `device_id`、无 UpdateGate |
| `lib.rs`：`auth.bootstrap()` → `Ok(true)` 时 **`finish_authorized_startup` 绕过 `auth.html`** | 强更门禁须覆盖该路径 |
| 用户数据：`dirs::data_dir()/AINews`（与 `install_dir` 分离） | — |
| 大包失败 fallback：portable + 7z SFX（`build-release-fast.ps1`） | 自更新 **不**支持；另有 LocalAppData portable 同步脚本 |
| `remotion_setup` 按 `app_version` 触发 runtime 升级 | — |

### 1.4 已锁定产品决策

| # | 决策 |
|---|------|
| 1 | **必须联网登录** 才能使用产品（暂不支持长期离线使用） |
| 2 | 自更新 **仅承诺 NSIS 安装用户**；便携/SFX 用户手动下载 |
| 3 | V1 平台：**Windows x86_64** |
| 4 | 默认 channel：**stable**；内测构建编译期 **beta** |
| 5 | `app_id`：**app_ai_news**（与 UserCenter 一致） |
| 6 | **Distribution 检查失败** 在登录页与 **bootstrap 自动进主界面** 路径 **同等阻塞**（重试，不静默跳过）；见 errata |

---

## 2. 目标 / 非目标

### 2.1 目标

1. **Tauri plugin-updater** 消费 UpdateService manifest；**minisign 验签**（公钥内嵌 `tauri.conf.json`）。
2. **持久化 `X-Device-Id`**（用户数据目录），用于灰度哈希；**非**硬件指纹。
3. **UpdateGate**：强更 / 网络阻塞 **先于** `ensure_backend_running`（spawn Python）与主界面导航。
4. **登录后可选更新** + 托盘/设置「检查更新」。
5. **CI**：build → sign → upload CDN → `POST /v1/admin/releases`（**仅 NSIS 成功构建**）。
6. 开发/调试：`AINES_DEV_MODE` 或 `debug_assertions` **跳过** UpdateGate。

### 2.2 非目标（V1）

1. Python `web_server` 内实现更新逻辑。
2. 增量 patch / delta 更新（整包 NSIS 替换）。
3. macOS / Linux 自动更新。
4. 便携版目录内就地替换文件。
5. Update 端点携带 UserCenter Bearer。
6. UpdateService 未注册 channel 的客户端探测 UI。

---

## 3. 架构选型

### 3.1 方案对比

| 方案 | 结论 |
|------|------|
| 自研 Rust 下载 + 验签 + 启 NSIS | ❌ 与网关「Tauri manifest 兼容」重复 |
| GitHub Releases `latest.json` | ❌ 无灰度/强更/集中关断 |
| **UpdateService + Tauri plugin-updater** | ✅ **采用** |

### 3.2 平面划分

```text
┌─────────────────────────────────────────────────────────┐
│ Identity Plane     UserCenter (auth.jiamenkou.online)   │
│ Distribution Plane UpdateService (update.jiamenkou.online)│
│ Data Plane         本地 Python API + SQLite + data/     │
│ Shell              Tauri 2（UpdateGate / 托盘 / 登录 UI） │
└─────────────────────────────────────────────────────────┘
```

### 3.3 检查 URL 模板

```text
https://update.jiamenkou.online/v1/update/app_ai_news/stable/{{target}}/{{current_version}}
```

**请求头**：`X-Device-Id: <uuid from {user_data}/device_id>`（check + download 均须携带）。

P1 **默认 Rust invoke** 封装 updater（避免 JS/Rust 双端 header 漂移）。

### 3.4 环境变量

| 变量 | 默认 | 说明 |
|------|------|------|
| `AINEWS_UPDATE_BASE_URL` | `https://update.jiamenkou.online` | 动态 endpoint 时用 |
| `AINEWS_UPDATE_APP_ID` | `app_ai_news` | |
| `AINEWS_UPDATE_CHANNEL` | `stable` | 内测 CI → `beta` |
| `AINEWS_SKIP_UPDATE` | — | 仅 dev/内部；**release 构建忽略** |

---

## 4. 设备标识（Device ID）

- 路径：`{user_data}/device_id`（与 `auth/` 同级）。
- UUID v4；生成失败 → UpdateGate **`Blocked`**，提示修复数据目录权限。

---

## 5. 更新检查与产品流程（在线 + 必须登录）

### 5.0 与 Cloud 启动序列对齐

```text
Tauri 启动
  → 2a. UpdateGate（Distribution）
  → 3. UserCenter 会话 / 登录 UI
  → 4. Cloud entitlements / sync（未来）
  → 5. ensure_backend_running（Python）— 仅 gate Allow/OptionalUpdate 且 Identity 已授权
  → 6. 主界面 WebView
```

强更 **优先于** Cloud sync；UpdateGate 失败 **不得** spawn Python。

### 5.1 原则

- 不为长期离线设计静默跳过。
- Update 与 UserCenter 网络失败 **同一档 UX**：重试。
- **单一模块** `update/gate.rs`（或等价）：`auth.html` 与 `lib.rs` **共用**，禁止双实现。

### 5.2 时机 A — UpdateGate（登录 UI + Auth Bootstrap）

**不变式**：任意进入 `finish_authorized_startup` / `auth_start_app` / `ensure_backend_running` 之前，须 **await UpdateGate**。

**触发点**

- `auth.html` 首屏（可先渲染表单；**提交登录 / 自动进主界面硬阻塞**）。
- `lib.rs`：`auth.bootstrap().await` → `Ok(true)` **同样**须 gate 通过（现网会 **绕过** 登录页，Blocking 修复点）。

| UpdateService 结果 | 行为 |
|--------------------|------|
| 204 | `Allow`；继续 Identity / 登录 |
| 200 + 非 effective_force | `OptionalUpdate`；允许继续；缓存 manifest（TTL ~15min） |
| 200 + effective_force | `ForceUpdate`；仅「立即更新」「退出」；**禁止** spawn Python |
| 网络/5xx/超时 | `BlockedNetwork`；阻塞 + 重试 |
| 400 | 可恢复错误；重试 + 日志；排查 `device_id` |

**Dev**：`AINES_DEV_MODE` / `debug_assertions` → 跳过 gate。

### 5.2.1 UpdateGate 状态机

| 状态 | 含义 |
|------|------|
| `Checking` | 请求进行中 |
| `Allow` | 无更新或 204 |
| `OptionalUpdate` | 200 且非强更 |
| `ForceUpdate` | effective_force |
| `BlockedNetwork` | 不可达 UpdateService / 超时（check 默认 15–30s） |

### 5.3 时机 B — 授权通过后、主界面

- 使用缓存的 `OptionalUpdate` manifest → Toast / banner。
- 强更 → 模态不可关。

### 5.4 时机 C — 使用中

- 托盘「检查更新…」；设置页版本信息（可选 V1.1）。
- 后台 check（可选 24h）：**不得**阻塞 UserCenter token 刷新（90s 循环）；失败 **不 logout**，记 `last_check_error`。

### 5.5 V1 在线登录与 Offline 代码路径

- **V1 产品**：UI **默认隐藏/禁用** 离线码；若保留 redeem，兑换后仍须 **Online 登录** 进主界面。
- UpdateGate **不**依赖 JWT；Offline 会话 **不**豁免强更。
- 与 desktop-cloud §1.4 #6 关系见 **errata**。

### 5.6 安装与重启

1. 仅 **NSIS 安装形态** 允许 `downloadAndInstall`（§8.1）。
2. download 超时 **30–60min**（与 check 超时分离）；强更 UI 暴露进度。
3. NSIS hooks + 用户数据保留 + Remotion marker 逻辑不变。

---

## 6. 模块与文件（拟新增/修改）

### 6.1 Rust

| 模块 | 职责 |
|------|------|
| `update/device_id.rs` | 读/写 `device_id` |
| `update/gate.rs` | **UpdateGate** 状态机；唯一进主界面/semaphore |
| `update/mod.rs` | `UpdaterExt` + headers + manifest 缓存 |
| `update/config.rs` | app_id、channel、endpoint |
| `update/install_kind.rs` | NSIS vs portable 探测（§8.1） |
| `commands.rs` | `update_check`, `update_download_install`, `update_gate_status` |
| `lib.rs` | bootstrap 前 gate；禁止未 Allow 时 `finish_authorized_startup` |
| `tauri.conf.json` | `plugins.updater`, `createUpdaterArtifacts`, pubkey |
| `capabilities/*.json` | updater 相关 permissions |

### 6.2 前端

- `auth.js`：gate UI（强更 / 网络重试）。
- 托盘 / `app_nav.js`：检查更新。

### 6.3 发布脚本

- `publish-update.ps1`：sign、upload、POST admin（**NSIS 存在性护栏**）。
- `build-release-fast.ps1`：产出 `.sig`；portable 分支 **不**调用 publish。

---

## 7. 签名与 CI

### 7.1 密钥

公钥 → `tauri.conf.json`；私钥 → CI `TAURI_SIGNING_PRIVATE_KEY`。

### 7.2 Release 注册

`POST /v1/admin/releases` 的 `version` **必须**与 `CARGO_PKG_VERSION` / `app_version.txt` 一致（publish 脚本校验）。

### 7.3 灰度与发布护栏

1. rollout 10% → 100%。
2. **仅当** `target/release/bundle/nsis/*-setup.exe` 存在且已签名才注册 UpdateService。
3. portable/SFX 产物仅人工下载渠道。

---

## 8. NSIS vs 便携包

| 安装方式 | 自动更新 |
|----------|----------|
| NSIS | ✅ |
| portable / SFX / LocalAppData 同步 | ❌ |

### 8.1 安装形态探测（运行时）

判定 NSIS 安装（实现择一或组合）：

- Windows Uninstall 注册表项 / NSIS 写入的 `$INSTDIR` 标记文件；或
- `install_dir` 与便携布局启发式（文档化具体规则于 `install_kind.rs`）。

非 NSIS：`check` 可提示新版本；**禁用** `downloadAndInstall`；链到 manual 下载页。

---

## 9. 安全

| 项 | 措施 |
|----|------|
| TLS | 生产强制 HTTPS |
| 完整性 | minisign + 内嵌 pubkey |
| `AINEWS_SKIP_UPDATE` | release 构建无效 |
| Admin / CDN | Bearer + download 域名白名单 |

---

## 10. 测试计划

### P0 门禁（合并 updater 前 MUST 绿）

| # | 场景 |
|---|------|
| P0-1 | staging endpoint 返回 **204** → plugin 映射 `NoUpdate` |
| P0-2 | signing 往返 + 篡改拒绝 |

### 功能

| # | 场景 | 期望 |
|---|------|------|
| 1 | bootstrap `Ok(true)` 且强更 | **不**进主界面、**不**启 Python |
| 2 | 204 | Allow + 正常登录 |
| 3 | OptionalUpdate | 登录 + 可稍后 |
| 4 | ForceUpdate | 全路径阻塞 |
| 5 | portable 形态 | 禁用 install |
| 6 | rollout 0% vs 100% | 204 vs 200 |
| 7 | `AINES_DEV_MODE` | skip gate |
| 8 | 升级后 | 数据保留；venv repair；Remotion |

---

## 11. 分阶段实施

| 阶段 | 内容 |
|------|------|
| **P0** | UpdateService + CDN + token；204 测；dogfood release |
| **P1** | UpdateGate + updater + bootstrap/auth 集成 |
| **P2** | 托盘/设置 + `publish-update.ps1` |
| **P3** | 灰度 SOP + `min_supported_version` 策略 |

**开工条件**：Blocking #1–#5 已写入正文（v0.2 ✅）+ P0 绿。

---

## 12. 开放问题

1. **大包下载 UX**：进度事件是否用 Tauri 事件还是纯 Rust 日志（实现期定）。
2. **install_kind 启发式**：以 NSIS 注册表为主还是标记文件为主（P1  Spike 1 天）。

~~204 行为~~、~~bootstrap 串行~~、~~cloud errata~~ → v0.2 / errata 已关闭。

---

## 首席架构师审阅

> 审阅日期：2026-10-01  
> 审阅人：首席架构师 Agent  
> 结论：**有条件批准（Conditional Approve）** — UpdateService + `tauri-plugin-updater` 为正确默认路径；v0.1 未闭合 bootstrap 旁路与 spawn Python 时点，已合入 v0.2 正文。

### 0.1 审阅发现与处置

| # | 严重度 | v0.1 风险 | v0.2 处置 |
|---|--------|-----------|-----------|
| 1 | **Blocking** | 仅 `auth.html` 强更；`bootstrap` → `finish_authorized_startup`  bypass | §5.2 不变式 + `update/gate.rs` |
| 2 | **Blocking** | 强更期间 Python 可能已启动 | §5.0 / §5.2 禁止未 Allow 时 `ensure_backend_running` |
| 3 | **Blocking** | 无 NSIS/portable 运行时判定 | §8.1 + `install_kind.rs` |
| 4 | **Blocking** | 204 未验收 | §10 P0-1 |
| 5 | **Blocking** | 与 PO 在线登录 / offline 码口径 | §5.5 + errata |
| 6 | High | cloud §3.2 无 Distribution 步骤 | §5.0 + errata |
| 7 | High | 客户端 `min_supported_version` | §1.2 effective_force |
| 8 | High | portable 构建误注册 release | §7.3 |
| 9 | High | capabilities 未列 | §6.1 |
| 10–15 | Med/Low | UX/超时/skip env 等 | 合入 §5.2.1、§5.4、§5.6、§9 |

### 0.2 架构接缝检查

| 检查 | 评估 |
|------|------|
| 平面划分 | ✅ |
| Identity vs Distribution | ✅ |
| 单一 UpdateGate seam | ✅ v0.2 命名 |
| NSIS 钩子 | ✅ |
| 版本源一致 | ⚠️ publish 脚本须校验 |

### 0.3 Blocking 项（实施前 MUST）

1. UpdateGate 覆盖 bootstrap 自动进主界面（§5.2）。  
2. 强更/BlockedNetwork 禁止 spawn Python（§5.0）。  
3. NSIS vs portable 运行时判定（§8.1）。  
4. plugin-updater 对 HTTP 204 的 P0 验证（§10）。  
5. V1 在线登录门禁与 errata（§5.5）。

### 附录：签核

| 字段 | 内容 |
|------|------|
| 文档 | v0.2 |
| 审阅日期 | 2026-10-01 |
| 签核人 | 首席架构师 Agent |
| 结论 | **有条件批准** |
| 下一步 | P0 基础设施 → P1 UpdateGate + updater 实现 |

**Blocking #1–#5 写入正文后：可以开工 P0/P1。**
