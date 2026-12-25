# AINews 桌面更新：minisign 公钥放哪儿

## 公钥（写进仓库、随安装包分发）

**唯一配置位置：**

`desktop/src-tauri/tauri.conf.json` → `plugins.updater.pubkey`

```json
"plugins": {
  "updater": {
    "pubkey": "<整段 minisign 公钥字符串，一行>",
    "endpoints": [ "..." ]
  }
}
```

要点（Tauri 官方约定）：

- 填的是 **公钥文件的完整文本内容**（通常以 `dW50cnVzdGVkIGNvbW1lbnQ6...` 开头的 Base64 行），**不是**文件路径。
- 客户端用这把公钥验证 UpdateService 返回的安装包签名；**私钥永不进仓库**。

当前仓库里 `pubkey` 仍是 **占位符**，发版前必须换成与 CI 私钥配对的真实公钥。

## 私钥（仅本机 / CI Secret）

1. 生成密钥对（推荐脚本，口令来自 `desktop/scripts/oss-upload.local.env`）：

   ```powershell
   cd desktop\scripts
   .\generate-updater-signing-key.ps1 -Force
   ```

   脚本会写入 `desktop/signing/ainews.key` 并自动更新 `tauri.conf.json` 的 `pubkey`。私钥只放在开发目录，不要写到用户目录。

2. 生成后会得到类似：

   - 私钥：`desktop/signing/ainews.key`（**勿提交 Git**，已在 `.gitignore`）
   - 公钥：`ainews.key.pub`（`generate-updater-signing-key.ps1` 已自动写入 `tauri.conf.json`；手动改时复制**整文件内容**）

3. 本机构建 / 签名时：

   - 口令：`AINEWS_TAURI_SIGNING_KEY_PASSWORD`（`oss-upload.local.env`，勿提交 Git）
   - 签 NSIS：`.\sign-release-installer.ps1 -AppVersion <版本>`
   - 或完整发版：`.\build-release-update.ps1 -AppVersion <版本> -SkipKeyGenerate`

   CI 也可设置 `TAURI_SIGNING_PRIVATE_KEY` + `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`。
   NSIS 构建产物旁会出现 `*.sig`，其内容用于 `publish-update.ps1` / UpdateService `signature` 字段。

## 与 UpdateService 的关系

| 组件 | 作用 |
|------|------|
| `tauri.conf.json` **pubkey** | 客户端验签 |
| `TAURI_SIGNING_PRIVATE_KEY` | 构建时对 `*-setup.exe` 签名 |
| UpdateService `signature` 字段 | 与 `.sig` 文件内容一致，供已内嵌 pubkey 的客户端校验 |

## 相关脚本

- `desktop/scripts/upload-release-oss.ps1` — 上传 NSIS + `.sig` 到 OSS `ainews-release`（见 `docs/desktop/oss-release-bucket.md`）
- `desktop/scripts/publish-update.ps1` — 上传 release 前检查 NSIS + `.sig` 存在
- 灰度与强更策略：`docs/superpowers/specs/2026-10-01-desktop-update-rollout-sop.md`
