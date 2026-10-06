# AINews 安装包 OSS（`ainews-release`）

与 KaiMing **alading-seedance-aicc** 同一套约定：华北2（北京）`oss-cn-beijing`、RAM 子账号 AK、S3 兼容环境变量名、前缀公共只读（方案 A）。

## Bucket

| 项 | 值 |
|----|-----|
| Bucket | `ainews-release` |
| Region | `oss-cn-beijing` |
| Endpoint | `https://oss-cn-beijing.aliyuncs.com` |
| 对象前缀 | `ainews/releases/stable/windows/` |
| 公网 URL 前缀 | `https://ainews-release.oss-cn-beijing.aliyuncs.com` |

## 凭证（勿提交 Git）

复制 `desktop/scripts/oss-upload.local.env.example` → `desktop/scripts/oss-upload.local.env`，填入与 alading 素材库同账号或专用 RAM 的 `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`（需对该前缀具备 `oss:PutObject`、`oss:GetObject`、`oss:ListObjects`；**清理旧版本**还需 `oss:DeleteObject`）。

参考 KaiMing 文档：`D:\git\KaiMing\docs\superpowers\specs\2026-06-23-seedance-asset-oss-storage-design.md` §4.7。

## Bucket 策略（匿名 GetObject，禁止 List）

在 OSS 控制台 → **ainews-release** → 权限控制 → **Bucket 授权策略**：

```json
{
  "Version": "1",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": ["*"],
      "Action": ["oss:GetObject"],
      "Resource": [
        "acs:oss:*:*:ainews-release/ainews/releases/stable/windows/*"
      ]
    }
  ]
}
```

UpdateService 的 `download_url` 须使用上述公网域名（或后续 CDN 域名，并在 UpdateService 白名单中登记）。

## 上传

构建 NSIS 后：

```powershell
cd D:\git\AINews
.\desktop\scripts\upload-release-oss.ps1
# 或指定版本
.\desktop\scripts\upload-release-oss.ps1 -AppVersion 1.0.20
```

脚本会上传 `AINews_<version>_x64-setup.exe` 与同目录 `.sig`，并打印 `publish-update.ps1` 所需的 `DownloadUrl`。

## 清理旧安装包

保留指定版本，删除前缀下其余 `AINews_*_x64-setup.exe` 及对应 `.sig`：

```powershell
.\desktop\scripts\prune-oss-releases.ps1 -KeepVersions 1.0.28
# 或保留多个：-KeepVersions 1.0.27,1.0.28
```

若 `ossutil rm` 返回 `403 AccessDenied`，在 RAM 策略中为该前缀增加 `oss:DeleteObject`，或在 OSS 控制台用主账号删除对象。

## 验证

```powershell
curl.exe -sSI "https://ainews-release.oss-cn-beijing.aliyuncs.com/ainews/releases/stable/windows/AINews_1.0.20_x64-setup.exe"
```

期望 `HTTP/1.1 200 OK`（或 `206`）；若 `403`，检查 Bucket 策略与对象 key 是否一致。
