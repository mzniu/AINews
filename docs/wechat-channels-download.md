# 视频号视频下载与本地解密（wechat_channels_download）

> 适用版本：视频号爆款雷达「下载视频」与 `/api/wechat-channels/*` 接口  
> 相关设计：`docs/superpowers/specs/2026-12-25-wechat-channels-local-wasm-keystream-spec.md`

视频号雷达的「下载视频」会调用一次 TikHub 详情接口，拿到**同一次响应**中的新鲜媒体 URL 与 `decode_key`，下载加密 MP4，在本机生成 128KB 密钥流并 XOR 解密前 128KB，校验 `ftyp` 后缓存并返回签名下载链接。

`decode_key` 与媒体 URL 每次响应都会轮换，这是解密失败最常见的原因，因此它们只存在于内存中，不落盘、不进日志、不进数据库与缓存元数据。

## 1. 密钥流模式

`WECHAT_CHANNELS_KEYSTREAM_MODE` 控制密钥流的来源，默认 `auto`：

| 模式 | 行为 | 适用场景 |
| --- | --- | --- |
| `auto`（默认） | 配置了 `WECHAT_CHANNELS_KEYSTREAM_API_URL` 用 `sidecar`，否则用 `local_wasm` | 兼容已部署 sidecar 的服务器；默认等价 `local_wasm` |
| `local_wasm` | 本地 Playwright headless Chromium 加载官方 WASM 生成密钥流 | 桌面端、开发机、可安装 Chromium 的服务器 |
| `sidecar` | 调用上游 `wechat-decrypt-api` 的 `POST /api/keystream` | 无浏览器/无 Playwright 的服务器部署 |
| `python` | 纯 Python `isaac64.py`（实验性，记录 warning） | 仅研究用途；**实测无法解密官方样本**，不要在生产启用 |

- **不做静默回退**：选定模式失败即抛 `KeystreamUnavailableError`，不会在模式之间自动切换。
- 未知模式值会报错并列出合法取值。
- 密钥流长度必须严格等于 131072 字节；不足或超出均视为失败，不会截断或补零。

## 2. 本地 WASM（local_wasm）

### 资产来源（方案 B）

官方 WASM 是微信专有二进制，不提交进仓库与发行包。首次使用时由 Python 侧从微信官方 CDN 下载到 `DATA_DIR/wechat-decrypt/`，并按固定 sha256 校验：

- CDN 基础路径：`https://aladin.wxqcloud.qq.com/aladin/ffmepeg/video-decode/1.2.46/`
- `wasm_video_decode.js`：174,692 bytes，sha256 `78faf7621959e30ba05c0acf7182dd14bcbd7dfe45529476649f39b20e5dbea3`
- `wasm_video_decode.wasm`：3,785,516 bytes，sha256 `dca796bacec37d8522c7983b3945e5d579bd74164e3b21f0ebc773be6dfc8b6e`

资产查找顺序：若设置 `WECHAT_CHANNELS_WASM_DIR`，只从该目录读取（目录缺失或 sha256 不符时直接报 `keystream_unavailable`，不会回退到其他目录）；否则依次查找 `DATA_DIR/wechat-decrypt` 与 `ROOT_DIR/static/wechat-decrypt`（手工放置的兼容路径），都无效时自动从 CDN 下载到 `DATA_DIR/wechat-decrypt`。  
仓库内置的 worker 页为 `static/wechat-decrypt/worker.html`（自写，MIT），只加载上述本地资产，不访问外网。

离线环境或 CDN 不可达且无缓存时，解密返回 `keystream_unavailable`。可预先在有网机器上运行一次下载（任意一次 `local_wasm` 解密，或 `python scripts/spike_wasm_keystream.py`），或通过 `WECHAT_CHANNELS_WASM_DIR` 指向已验证资产的目录。

### 运行依赖与线程模型

- Python 依赖：`playwright==1.62.0`（见 `requirements.txt`）；首次需要 `playwright install chromium`。
- 桌面包在首次运行时通过 `desktop/scripts/install-playwright-chromium-cn.py` 下载安装 Chromium（安装包不内置浏览器）。
- Playwright sync API 有线程亲和性：所有 Playwright 操作集中在专属单线程 `ThreadPoolExecutor(max_workers=1)` 中执行，超时后丢弃整代执行器/会话，下一次调用自动重建。

## 3. 可选 sidecar

```bash
docker run -d -p 3000:3000 --shm-size=2gb evil0ctal/wechat-decrypt-api:latest
```

```env
WECHAT_CHANNELS_KEYSTREAM_MODE=sidecar   # 或 auto + 配置 URL
WECHAT_CHANNELS_KEYSTREAM_API_URL=http://127.0.0.1:3000
```

sidecar 失败同样直接返回 `keystream_unavailable`，错误消息不回显响应体或带 token 的 URL。

## 4. 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WECHAT_CHANNELS_KEYSTREAM_MODE` | `auto` | `auto` / `local_wasm` / `sidecar` / `python` |
| `WECHAT_CHANNELS_KEYSTREAM_API_URL` | 空 | sidecar 基地址 |
| `WECHAT_CHANNELS_WASM_DIR` | 空 | 覆盖 WASM 资产目录 |
| `WECHAT_CHANNELS_CACHE_TTL` | `86400` | 缓存有效期（秒，下限 300） |
| `WECHAT_CHANNELS_DOWNLOAD_LINK_TTL` | `3600` | 签名下载链接有效期（秒，下限 60） |
| `WECHAT_CHANNELS_DOWNLOAD_SIGNING_SECRET` | 取 API Key 或开发默认值 | 下载 token 的 HMAC 密钥；生产必须显式设置 |
| `WECHAT_CHANNELS_DOWNLOAD_API_KEY` / `_API_KEYS` | 空 | `/api/wechat-channels/*` 的外部服务鉴权 |

## 5. 费用、缓存与清理

- **费用**：首次下载或缓存过期后的「重新下载」会调用一次 TikHub 视频详情接口（与「获取详情」一样按单次预估费用计费）；缓存有效期内再次下载直接返回签名链接，不调用 TikHub、不再计费。下载失败时 TikHub 详情请求已经发出，run 的 `charge_state` 保持 `unconfirmed`/`estimated`（不代表未扣费）。
- **缓存位置**：`DATA_DIR/wechat_channels_download/`，源缓存键为 `sha256("ainews-source:{observation_id}")[:24]`，落盘 `<key>.mp4` 与 `<key>.json`。
- **缓存元数据**：仅存 `source, title, file_size, object_id, cover_url, cached_at, filename`；不含 `decode_key`、媒体 URL。
- **原子写入**：先写唯一命名的 `<key>.mp4.<pid>.<rand>.tmp` → `os.replace` 到 `<key>.mp4`，再写 `<key>.json.<pid>.<rand>.tmp` → `os.replace` 到 `<key>.json`；任何一步失败清理本请求的临时文件并返回 `cache_write_failed`。
- **一致性校验**：读取缓存时校验 `meta.file_size == mp4 实际大小`，不一致视为缓存未命中并删除该条缓存；TTL 过期视为未命中。
- **过期清理**：ingestion worker 每日清理分支（与雷达 run 清理同处、同一线程串行执行）调用 `purge_expired_cache_files()`，删除超过 `WECHAT_CHANNELS_CACHE_TTL` 的 `.mp4` 与配套 `.json`、过期孤立 `.json`，以及超过 1 小时的残留 `.tmp`。
- **大小上限**：单次下载内存上限 512MB，超过即返回 `download_failed`。
- **下载域名**：仅允许微信/腾讯 CDN（`qq.com`、`qpic.cn`、`weixin.qq.com`），HTTP 自动升级 HTTPS，重定向逐跳校验且最多 5 次。
- **前端**：下载按钮与确认弹窗提示计费与免费缓存规则；运行记录中缓存已过期的成功下载任务显示「重新下载」，点击后重新走一次 TikHub 详情（计费）。

## 6. 错误码

`video_download` run 的 `error_code` 与 `error_message`：

| error_code | 触发原因 | 处理建议 |
| --- | --- | --- |
| `keystream_unavailable` | WASM 资产缺失/校验失败、Playwright 未安装、浏览器启动失败、WASM 加载或生成超时、密钥流长度不符、sidecar 不可用 | 检查网络以完成首次资产下载；确认已安装 Playwright Chromium；服务器可配置 sidecar；在设置弹窗或 `/providers` 查看 `keystream` 状态 |
| `decrypt_failed` | 解密后 `ftyp` 校验失败（`decode_key` 与文件不匹配或密钥流不兼容） | 重试会重新获取新鲜详情；持续失败请检查模式是否为 `python` 或 sidecar 版本 |
| `download_failed` | 下载网络错误、HTTP 错误、重定向过多、超过 512MB | 稍后重试或查看日志中的 HTTP 状态 |
| `media_url_rejected` | TikHub 返回的媒体地址不在微信/腾讯 CDN 白名单 | 检查响应来源，勿信任非腾讯域名 |
| `invalid_detail` | 详情响应缺少 media / decode_key | 重新搜索获取新的 `exportId` 后再下载（`exportId` 为短时引用） |
| `cache_write_failed` | 原子写入缓存失败（磁盘空间、权限） | 检查磁盘空间与 `DATA_DIR` 写权限 |
| `video_detail_empty` | TikHub 详情响应中没有可下载的作品 | 重新搜索该作品后重试；仍为空则确认作品是否已下架 |
| `provider_error` | 其他未分类异常 | 查看服务日志 |

## 7. 可观测性

`GET /api/channel-radar/pilot/providers` 返回 `keystream` 诊断块（不启动浏览器、不触发下载、不泄露密钥）：

```json
{
  "keystream": {
    "mode": "auto",
    "effective_mode": "local_wasm",
    "mode_valid": true,
    "wasm_assets_ready": true,
    "wasm_asset_dir": "D:/git/AINews/data/wechat-decrypt",
    "worker_html_ready": true,
    "playwright_importable": true,
    "sidecar_configured": false
  }
}
```

雷达页面「试点设置」弹窗底部显示只读状态行，例如「解密：本地官方 WASM（就绪）」或「解密未就绪：缺少本地 WASM 资产…」。

## 8. 验证方法

```bash
# 单元测试（模式分发、严格长度、路由/解密错误映射、缓存原子写与清理等）
venv/Scripts/python.exe -m pytest tests/test_wechat_channels_keystream.py \
  tests/test_wechat_channels_download_api.py \
  tests/test_wechat_channels_download_cache.py -q

# 雷达下载端到端（TestClient + 临时 SQLite + fake TikHub + 本地 mock media + 固定 keystream）
venv/Scripts/python.exe -m pytest tests/test_channel_radar_download_e2e.py -q

# 桌面打包：worker.html 入包校验 + 冻结布局首次 WASM 下载到 DATA_DIR
venv/Scripts/python.exe -m pytest tests/test_wechat_channels_desktop_packaging.py -q

# 真实 WASM 集成测试（必须带 AINEWS_REQUIRE_WASM_TESTS=1，缺 Chromium/资产会直接失败）
AINEWS_REQUIRE_WASM_TESTS=1 venv/Scripts/python.exe -m pytest -m wasm_integration -q

# 真实 sidecar 回归（先启动上游 wechat-decrypt-api，再带 URL 运行）
AINEWS_SIDECAR_TEST_URL=http://127.0.0.1:3100 venv/Scripts/python.exe -m pytest -m sidecar_integration -q

# M0 spike：验证 CDN 资产、WxIsaac64 契约与官方样本解密基线
venv/Scripts/python.exe scripts/spike_wasm_keystream.py
```

真实 sidecar 回归步骤（本机无 Docker 时也可用 Node 直接运行上游 `api-service`）：

```bash
cd /d/git/WeChat-Channels-Video-File-Decryption/api-service
npm install
# 若 Node 版 Playwright 与已下载的 Chromium 版本不一致，可对齐到与桌面包相同的 1.62.0
npm install --no-save playwright@1.62.0
PORT=3100 node server.js
```

`sidecar` 模式生成的密钥流同样应与上面的基线 sha256 一致，并能把 `tests/fixtures/wechat_channels/wx_encrypted_prefix.bin` 解出 `ftyp`。

桌面打包产物核对：

- `stage-app-bundle-copy.ps1` 会复制 `static/` 整个目录，`static/wechat-decrypt/worker.html` 随包进入 `bundle-resources/app/static/wechat-decrypt/`。
- `build-release.ps1` 与 `build-release-fast.ps1` 在拷贝后调用 `desktop/scripts/verify-wechat-decrypt-assets.py --app-dir <app>`，缺少 worker 页面或误将 `wasm_video_decode.{js,wasm}` 打入包内都会让构建失败（方案 B）。
- 首次下载流程由 `tests/test_wechat_channels_desktop_packaging.py` 在 `AINEWS_RESOURCE_DIR`/`AINEWS_DATA_DIR` 冻结布局下验证：worker 页面来自资源目录，WASM 资产下载到 `DATA_DIR/wechat-decrypt`。

`local_wasm` 基线（`decode_key=2136343393`，反转后 131072 字节密钥流 sha256）：`49b96d6fc75ba5215fbb773ce98f6b20f6441a7ac40abc9582b1e42c5f3cd9d8`。

人工校验 14MB 完整样本 `wx_encrypted.mp4` 时，完整解密结果 sha256 应为 `37d222b744b68a71a8bed4843c46bbffd17ce259fc9078cb9e7070610a99039a`，且尾部字节未被改写。

## 9. 安全与合规

- 仅前 128KB 参与 XOR 解密；解密前先校验输入已是 MP4（幂等），解密后校验偏移 4 处为 `ftyp`。
- worker 页通过 Playwright catch-all 路由只放行内部域 `wechat-decrypt.local` 的本地资源（`worker.html`、WASM JS/WASM），其他请求一律 `abort`，不访问外网或 CDN。
- 浏览器使用无持久化上下文，不落用户数据。
- 方案 B 不在仓库/发行包内分发微信二进制；上游 `WeChat-Channels-Video-File-Decryption` 的 MIT 许可仅覆盖其项目代码，WASM 文件来自微信官方 CDN v1.2.46，使用前请自行确认合规要求。
- 纯 Python `isaac64.py` 保留在仓库中但不在默认链路，仅在显式 `WECHAT_CHANNELS_KEYSTREAM_MODE=python` 时惰性加载。
