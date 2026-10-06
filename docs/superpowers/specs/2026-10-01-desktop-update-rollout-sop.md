# AINews 桌面更新：灰度与强更 SOP（P3）

> 关联：`docs/superpowers/specs/2026-10-01-desktop-self-update-design.md`  
> UpdateService Admin API · channel `stable` · `app_ai_news`

## 1. 发布前检查

- [ ] `CARGO_PKG_VERSION` / `tauri.conf.json` / `config/app_version.txt` 一致
- [ ] NSIS `AINews_{version}_x64-setup.exe` 构建成功（**非** portable/SFX）
- [ ] `TAURI_SIGNING_PRIVATE_KEY` 已设，同目录有 `{setup.exe}.sig`
- [ ] `tauri.conf.json` → `plugins.updater.pubkey` 为 **真实** minisign 公钥（见 `docs/desktop/minisign-and-pubkey.md`）
- [ ] 安装包已上传 CDN，URL 在 UpdateService **download_url 白名单**内

## 2. 注册 Release（建议流程）

```powershell
$env:AINEWS_UPDATE_ADMIN_TOKEN = "<Bearer>"
.\desktop\scripts\publish-update.ps1 `
  -AppVersion "1.0.20" `
  -DownloadUrl "https://cdn.example.com/AINews_1.0.20_x64-setup.exe" `
  -Notes "## 1.0.20`n- ..." `
  -RolloutPercentage 10
```

| 阶段 | rollout_percentage | 说明 |
|------|-------------------|------|
| 金丝雀 | **10** | 观察 24–48h：崩溃、登录、发布、Remotion |
| 扩大 | **50** | PATCH Admin 或新 release |
| 全量 | **100** | 稳定后 |

灰度命中由 UpdateService 对 `(X-Device-Id, release.id)` 哈希；**不要**改 device_id 逻辑做「人工白名单」（除非走 Admin 侧能力）。

## 3. 强更策略

| 场景 | 做法 |
|------|------|
| 安全/协议破坏性 | `force_update: true` 或设 `min_supported_version` |
| 淘汰旧客户端 | `min_supported_version: "1.0.18"` — 客户端本地也会 OR 成强更 |
| 紧急回滚 | 将错误 release `is_active: false`，或发布更高 patch 并 `force_update` |

强更后用户仅在登录页见「必须更新」；**bootstrap 自动进主界面** 同样被 UpdateGate 拦截。

## 4. 回滚

1. `PATCH /v1/admin/releases/{id}` → `is_active: false`
2. 或注册上一稳定版本的 release（`rollout_percentage: 100`）
3. **不要**向 UpdateService 注册 portable-only 构建

## 5. 验证清单（发版后）

- [ ] 204：已是最新版本客户端登录正常
- [ ] 200 可选更新：设置 → 关于 → 检查更新有提示
- [ ] 200 强更：登录页阻塞，NSIS 安装后数据目录保留
- [ ] 便携目录（无 `.ainews-nsis-install`）：仅提示，无 `downloadAndInstall`

## 6. 环境变量（运维）

| 变量 | 用途 |
|------|------|
| `AINEWS_UPDATE_ADMIN_TOKEN` | Admin API Bearer |
| `TAURI_SIGNING_PRIVATE_KEY` | 构建签名 |
| `AINEWS_UPDATE_BASE_URL` | 仅 staging 网关 |

客户端 channel 以 **编译期 stable/beta** 为准，见 `AINEWS_UPDATE_CHANNEL` / spec §3.4。
