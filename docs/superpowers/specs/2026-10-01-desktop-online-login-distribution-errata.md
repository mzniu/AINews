# Errata：在线登录 vs 订阅缓存宽限 vs Distribution 强更

> 日期：2026-10-01  
> 关联：  
> - `docs/superpowers/specs/2026-09-04-desktop-cloud-subscription-design.md` §1.4 #6、§3.2  
> - `docs/superpowers/specs/2026-10-01-desktop-self-update-design.md`

## 背景

desktop-cloud v1.1 **§1.4 #6** 写「订阅状态缓存 7 天宽限」与可选 **离线 license**；自更新 spec v0.2 与产品口径为 **V1 须在线 UserCenter 登录**、Distribution **UpdateGate** 在进主界面前执行。三者易被误读为互相矛盾。

## 澄清（V1 桌面）

1. **§1.4 #6 宽限**指 **Cloud Control Plane entitlements 缓存**在短期不可达 Cloud 时的软限制语义，**不等于**免 UserCenter 登录、**不等于**免 UpdateService 检查、**不等于**长期离线使用产品。
2. **UpdateGate（强更 / 版本检查失败重试）** 优先于 Cloud sync / entitlements；**不**因 entitlements 本地缓存而跳过。
3. **Distribution 检查失败**（UpdateService 不可达）在 **登录页与 `auth.bootstrap()` 自动进主界面路径** 上同等阻塞（重试，不静默跳过），与「必须联网登录」一致。
4. 代码中 **`AuthMode::Offline` / 离线码** 若保留：V1 产品 **默认隐藏或禁用** 入口；若兑换后仍须 **Online 登录** 才进入主界面。离线授权 **不**豁免强更。

## desktop-cloud §3.2 启动序列修订（插入步骤）

在原文步骤 2（Tauri 启动）之后插入：

| 步骤 | 内容 |
|------|------|
| **2a** | **UpdateGate**：检查 UpdateService；`ForceUpdate` → 仅「更新 / 退出」；`BlockedNetwork` → 重试；`Allow` / `OptionalUpdate` → 继续 |
| 3+ | 原步骤 3 起：**仅当** gate 为 `Allow` 或 `OptionalUpdate` 且 Identity 已授权后，才 `ensure_backend_running`（spawn Python） |

## desktop-cloud §4.3 Tauri 功能清单增补

- **应用自更新**：UpdateService + `tauri-plugin-updater` + NSIS 整包（见 self-update spec）。
