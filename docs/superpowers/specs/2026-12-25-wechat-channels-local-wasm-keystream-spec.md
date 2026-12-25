# 视频号雷达本地 WASM 密钥流集成设计（local_wasm）

> 日期 2026-12-25
> 文档状态 草案 v2，已按架构师评审修订（见文末评审记录）；M0 spike 已完成（2026-12-25），结论见 §组件 1
> 模块 AINews / 视频号爆款雷达 / 视频号视频下载解密
> 关联设计 2026-12-23-wechat-channels-viral-radar-phase1-design.md

## 决策摘要

视频号雷达已经在结果复核页提供「下载视频」：`video_download` run 用 TikHub 的 `export_id` + `object_nonce_id` 换取同一次响应里的新鲜媒体 URL 与 `decode_key`，下载加密 MP4，解密并缓存，返回签名下载链接。

当前唯一被验证可用的密钥流来源是外部 sidecar（`WECHAT_CHANNELS_KEYSTREAM_API_URL` → `evil0ctal/wechat-decrypt-api` 的 `POST /api/keystream`）。AINews 自带的纯 Python `isaac64.py` 兜底**实测无法解密上游官方样本**（`wx_encrypted.mp4` + `decode_key=2136343393`，四种 word_format 与正反序均解不出 `ftyp`），而现有测试 mock 了解密函数，未暴露该问题。

本设计确定：

1. **以 `local_wasm` 为实际默认行为**：官方微信 WASM（`wasm_video_decode.js` + `wasm_video_decode.wasm`，v1.2.46）内置进 AINews（资产获取方式见合规决策），用项目已有的 Playwright（headless Chromium）加载本地 worker 页，调用 `Module.WxIsaac64(decode_key).generate(131072)` 生成 128KB 密钥流。环境变量 `WECHAT_CHANNELS_KEYSTREAM_MODE` 默认 `auto`：已配置 sidecar URL 时用 sidecar（兼容现有部署），否则走 `local_wasm`；也可显式指定 `local_wasm` / `sidecar` / `auto` / `python`。
2. **保留 `sidecar` 模式**作为可选/云端部署形态（`WECHAT_CHANNELS_KEYSTREAM_API_URL`），通过 `WECHAT_CHANNELS_KEYSTREAM_MODE` 显式选择，**取消任何静默回退**（失败即报错，不在模式间自动切换）。
3. **纯 Python `isaac64.py` 不再进入默认解密链路**；仅在显式 `python` 实验模式下允许，且必须先通过官方样本 parity 测试才能提升。
4. 本地 WASM 执行器使用**专属单线程（ThreadPoolExecutor(max_workers=1)）+ 请求队列 + 总超时**：Playwright sync API 有线程亲和性，严禁跨线程共享页面对象（架构师 P0 意见）。
5. 复用现有 `wechat_channels_download` 管线（CDN 白名单、XOR 前 128KB、`ftyp` 校验、缓存、签名 token），雷达侧补齐错误分类、可观测性、缓存生命周期与 UI 提示。
6. **资产再分发合规先确认**：官方 WASM 是微信专有二进制，上游仓库的 MIT 许可不自动覆盖其再分发（架构师 P0 意见）。spec 提供两种资产来源（内置 / 首次从官方 CDN 按 sha256 拉取并缓存），M1 实施前需确定采用哪种。

不集成上游的 `index.html` 浏览器解密器和 `/api/decrypt` 上传式接口：AINews 已在本地完成 XOR，只需要官方 WASM 提供的密钥流能力。

## 目标与范围

### 目标

- 在**不配置外部 sidecar** 的情况下，雷达「下载视频」能用官方 WASM 生成密钥流并成功解密、缓存、下载。
- 本地 WASM 与上游 `wechat-decrypt-api` 的 `/api/keystream` 输出一致，且用官方样本做真实（非 mock）解密验证。
- 解密/下载失败时给出可操作的错误分类与中文提示，而不是含糊的“解密失败”。
- 桌面端（Tauri + 打包的 Python 后端与 Playwright Chromium）开箱即用；同时保留 sidecar 模式给服务器/无浏览器环境。
- 保持现有安全约束：`decode_key`、媒体 URL 不落盘、不进日志、不进观测表/缓存 meta。

### 不在本次范围内

- 修复或重新逆向纯 Python `isaac64.py`（作为后续独立任务；本设计只把它移出默认链路）。
- 在浏览器前端解密（解密仍在后端下载流程内完成）。
- 把加密视频上传到 sidecar 的 `/api/decrypt` / `/api/decrypt-concurrent`。
- 为 AnyData 观测提供下载（当前仅 TikHub 有 `export_id` 详情引用）。
- 流式分片下载重构（当前 512MB 内存上限保持不变；原子写缓存列入本次，流式优化列为后续）。
- 修改 TikHub 供应商适配器语义、雷达评测门槛与数据模型。

## 现状与问题

### 已有基础

| 能力 | 位置 | 说明 |
| --- | --- | --- |
| TikHub 新鲜详情 | `services/channel_radar/providers/tikhub.py:200` `fetch_video_detail` | `export_id` + 可选 `object_nonce_id` |
| 下载入队 | `services/channel_radar/service.py:417` `enqueue_video_download` | 缓存直返、pending/running 去重、预算校验 |
| run 执行 | `services/channel_radar/service.py:676-695` | 详情 → `prepare_download_for_detail` → 结果摘要 |
| 下载/解密/缓存 | `services/wechat_channels_download/service.py:165` | 腾讯 CDN 白名单、HTTP→HTTPS、512MB 上限、缓存 |
| 解密 | `services/wechat_channels_download/decrypt.py` | XOR 前 131072 字节 + `ftyp` 校验；sidecar + 纯 Python 兜底 |
| 下载链接 | `api/routes/wechat_channels_download_routes.py`、`tokens.py` | 签名 token，有效期默认 1h |
| 前端 | `static/js/channel_radar_pilot.js` | 「下载视频」/「再次下载」、桌面端保存 |

### 问题清单

1. **本地无 WASM 能力**：仓库没有官方 WASM 资产，也没有本地执行它的代码。
2. **纯 Python 兜底不可用**：实测官方样本解密失败；`decrypt.py` 在 sidecar 失败时静默回退到它，导致失败原因被掩盖。
3. **模式不可观测**：设置弹窗/API 不暴露当前密钥流模式、WASM 资产是否存在、Playwright 是否可用。
4. **错误分类粗糙**：`prepare_download_for_detail` 把解密异常统一包装为 `WechatChannelsDownloadError`，雷达 run 无法区分“密钥流不可用 / key 与文件不匹配 / 下载失败 / 非法媒体域名”。
5. **缓存写入非原子**：`video_path.write_bytes` + `write_cache_meta` 中途失败可能留下半成品，后续缓存命中即损坏。
6. **缓存生命周期不闭环**：缓存 TTL 24h，雷达 run 保留 30 天；过期后 run 列表的「再次下载」失效且没有清理过期缓存文件的明确任务。
7. **下载阻塞 worker 队列**：`video_download` 同步跑在 `process_one_pending_run`（每 5s 最多一条），大文件下载会占用队列线程；需至少给清晰超时与错误，线程隔离列为可选优化。

## 架构与数据流

```
雷达页面“下载视频”
  │ POST /api/channel-radar/pilot/observations/{id}/download
  ▼
enqueue_video_download
  ├─ 命中未过期缓存 → 直接返回签名链接（0 TikHub 费用）
  ├─ 有 pending/running → already_queued
  └─ 新建 video_download run（预扣 1 次 TikHub 详情费用）
        │ ingestion worker 每 5s 处理至多一条 pending
        ▼
process_one_pending_run (kind == video_download)
  1) TikHub fetch_video_detail(export_id, object_nonce_id)   ← 同一响应内 URL + decode_key
  2) prepare_download_for_detail(detail_item, source_key=observation_id)
       ├─ resolver._extract_media → media_url, decode_key（仅内存）
       ├─ 腾讯 CDN 白名单 + HTTPS 规范化
       ├─ requests 下载加密 MP4（≤512MB，最多 5 次重定向，逐跳校验）
       ├─ build_keystream(decode_key)：
       │     mode=local_wasm（默认）→ Playwright headless Chromium
       │       page.route 本地 fulfill worker.html / wasm js / wasm
       │       → Module.WxIsaac64(decode_key).generate(131072)
       │       → JS reverse() → base64 → Python bytes（131072）
       │     mode=sidecar → POST {base}/api/keystream（现有实现）
       │     mode=auto    → 配了 sidecar URL 用 sidecar，否则 local_wasm
       │     mode=python  → 仅实验开关，默认不使用
       ├─ XOR 前 min(131072, len) 字节 → 校验 offset 4 == "ftyp"
       └─ 临时文件写入 → os.replace → 缓存 {file_id}.mp4 + {file_id}.json
  3) 写 result_summary_json {file_id, title, file_size, filename}
  4) _video_download_run_link → /api/wechat-channels/files/{token}
```

## 组件设计

### 1. WASM 资产与 worker 页

**资产路径解析（需支持冻结打包与配置覆盖；方案 B）**：

- **worker 页（仓库内置）**：`Config.ROOT_DIR / "static" / "wechat-decrypt" / "worker.html"`（`Config.ROOT_DIR` 来自 `src/utils/paths.py:get_resource_dir()`，桌面 Nuitka 冻结包通过 `AINEWS_RESOURCE_DIR`/`sys.frozen` 解析）。
- **WASM 资产目录（运行时缓存）**：`Config.DATA_DIR / "wechat-decrypt"`，首次使用时从官方 CDN 下载并校验 sha256 到此。
- 环境变量覆盖：`WECHAT_CHANNELS_WASM_DIR` 可指向任一已含验证过资产的目录；状态诊断返回实际解析到的目录与文件是否存在。
- 查找顺序（WASM 资产）：`WECHAT_CHANNELS_WASM_DIR` → `DATA_DIR/wechat-decrypt` → `ROOT_DIR/static/wechat-decrypt`（兼容手工放置）。

**资产来源（已确认：方案 B，2026-12-25）**：官方 WASM 是微信专有二进制，上游仓库的 MIT 许可只覆盖其项目代码。经确认官方 CDN 可访问且内容与本地上游一致，**采用方案 B**：不把微信二进制提交进仓库/发行包；首次使用时由 Python 侧从官方 CDN 下载到 `DATA_DIR/wechat-decrypt/`，按 sha256 钉死校验后使用。

- CDN：`https://aladin.wxqcloud.qq.com/aladin/ffmepeg/video-decode/1.2.46/`（响应为 `Content-Encoding: gzip`，HTTP 客户端需自动解压；`requests` 默认解压，注意不要再次 `gzip.decompress`）。
- `worker.html`（自写，MIT）仍内置在仓库/包内；只有两个微信二进制资产按需获取。`worker_release.js` **不需要**（我们的 worker 页不使用上游的 worker RPC 封装，spike 已验证仅需 JS+WASM 两个文件即可）。
- 校验失败、下载失败或离线且无缓存 → 抛 `KeystreamUnavailableError`（中文原因），不静默继续。

**目录**：`Config.DATA_DIR / "wechat-decrypt"`（缓存目录；`WECHAT_CHANNELS_WASM_DIR` 可覆盖）。`static/wechat-decrypt/worker.html` 为仓库内置的 worker 页。

| 文件 | 大小（CDN 解压后） | sha256（钉死值） | 说明 |
| --- | ---: | --- | --- |
| `wasm_video_decode.js` | 174,692 | `78faf7621959e30ba05c0acf7182dd14bcbd7dfe45529476649f39b20e5dbea3` | 微信官方 Emscripten 加载器 v1.2.46（LF 换行；本地上游 Windows 检出为 CRLF 故字节不同） |
| `wasm_video_decode.wasm` | 3,785,516 | `dca796bacec37d8522c7983b3945e5d579bd74164e3b21f0ebc773be6dfc8b6e` | 微信官方 WASM，embind 运行时注册 `Module.WxIsaac64` |
| `worker.html` | < 5KB | — | 仓库内置（`static/wechat-decrypt/worker.html`），精简自上游 `api-service/worker.html`（MIT） |

- **不下载**：`wasm_video_decode.wat`（51MB）、`wasm_video_decode_fallback.js`（21MB）、`worker_release.js`（34KB，spike 确认不需要）。
- **worker 页不放运行时 CDN 回退**：worker 页只加载本地资产，不访问 `aladin.wxqcloud.qq.com`，避免网络依赖与远端代码执行。（方案 B 的下载只发生在 Python 侧资产获取阶段，并做 sha256 校验。）

**M0 接口 spike 结论（已完成，2026-12-25）**：脚本 `scripts/spike_wasm_keystream.py`，缓存 `data/wechat-decrypt-spike/`。
1. **route fulfill 兼容**：`page.route("http://wechat-decrypt.local/**")` 本地 fulfill 可正常加载 `wasm_video_decode.js` 与 `.wasm`（`Content-Type: application/wasm`）；无需 AINews HTTP 服务或 `/static/` 路由。其余请求一律 `abort()`。
2. **WxIsaac64 契约**：`WxIsaac64` 不在 JS 字面量中，而是 embind 在 WASM 初始化后动态挂到 `Module` 上；就绪信号为 `typeof Module !== 'undefined' && typeof Module.WxIsaac64 !== 'undefined'`（ready 约 0.32–0.39s）。页面需先设置 `window.VTS_WASM_URL`（指向 fake 域名下的 `.wasm`）与 `window.MAX_HEAP_SIZE = 33554432`，再加载 JS。
   - 调用：`const decryptor = await new Module.WxIsaac64(String(decodeKey)); await decryptor.generate(131072); await decryptor.delete();`（`await` 兼容同步/异步返回；`generate` 完成后同步触发 `window.wasm_isaac_generate(ptr, size)`；生成耗时约 12–15ms）。
   - 回调内从 `Module.HEAPU8` 读取 `ptr,size` 并 **反转** 得到最终 XOR 密钥流。
3. **线程模型已验证**：在 `ThreadPoolExecutor(max_workers=1)` 专属线程内完成 Playwright start/launch/page/evaluate，调用线程与执行线程 ID 不同，全流程约 1.6–2.5s。
4. **基线（回归用）**：`decode_key=2136343393`，keystream 长度 131072；
   - 最终（反转后）keystream sha256：`49b96d6fc75ba5215fbb773ce98f6b20f6441a7ac40abc9582b1e42c5f3cd9d8`（两次独立运行一致）
   - 未反转 raw sha256：`2c5672f8056810274e30eb95876c165e0974486d5ad0ffb7e2859c5aa2a8701e`，head16：`23766a3699fb876a75d5a232994844ab`
5. **官方样本验证**：`wx_encrypted.mp4`（14,088,528 bytes）前 128KB XOR 后 `[4:8] == b"ftyp"`（brand `isom`/`iso2`/`avc1`/`mp41`）；完整文件 top-level boxes：`ftyp(32) moov(57570) free(8) mdat(14030918)`；尾部未改动；完整解密文件 sha256：`37d222b744b68a71a8bed4843c46bbffd17ce259fc9078cb9e7070610a99039a`。

**worker.html 必需内容**（参考上游 `api-service/worker.html`）：

```html
<script>window.VTS_WASM_URL = 'wasm_video_decode.wasm';</script>
<script src="wasm_video_decode.js"></script>
<script>
  let keystreamData = null;
  window.wasm_isaac_generate = function (ptr, size) {
    const wasmArray = new Uint8Array(Module.HEAPU8.buffer, ptr, size);
    keystreamData = new Uint8Array(size);
    keystreamData.set(Array.from(wasmArray).reverse()); // 官方要求：必须反转
  };
  window.generateKeystream = async function (decodeKey) {
    // 等待 Module.WxIsaac64 就绪（轮询/超时）→ new Module.WxIsaac64(decodeKey)
    // → decryptor.generate(131072) → decryptor.delete()
    // → 分块 String.fromCharCode + btoa 返回 base64
  };
</script>
```

（具体实现需对照上游 `index.html` 中使用 WASM 的部分，确认 `new Module.WxIsaac64(decodeKey)` 与 `wasm_isaac_generate` 回调名/时序一致。）

### 2. `services/wechat_channels_download/keystream.py`

统一密钥流出口：

```python
class KeystreamUnavailableError(WechatChannelsDecryptError): ...

def get_keystream_mode() -> str: ...          # 读 WECHAT_CHANNELS_KEYSTREAM_MODE，校验枚举
def get_keystream(decode_key: str) -> bytes:  # 按模式分发；失败抛 KeystreamUnavailableError
def get_keystream_status() -> dict: ...       # 诊断用：模式、资产路径/存在性、playwright 可导入、sidecar URL 是否配置
```

**模式语义**（`WECHAT_CHANNELS_KEYSTREAM_MODE`，默认 `auto`）：

| 模式 | 行为 | 适用 |
| --- | --- | --- |
| `local_wasm` | 只用本地 WASM + Playwright | 显式强制本地（桌面端默认生效路径） |
| `sidecar` | 只用 `WECHAT_CHANNELS_KEYSTREAM_API_URL` | 服务器部署、无 Chromium 环境 |
| `auto`（默认） | 配了 sidecar URL 用 sidecar，否则 local_wasm | 兼容现有 sidecar 部署；未配 URL 时等价 local_wasm |
| `python` | 纯 Python `Isaac64`，实验性，记录 warning | 仅研究用途，默认禁用 |

- **无静默回退**：选定模式失败即抛 `KeystreamUnavailableError`（如 `local_wasm` 失败不会改用 `python`；`sidecar` 失败不会改用 `local_wasm`）。`auto` 的“选择”只发生在调用前，不在失败后。
- 默认 `auto` 而不是 `local_wasm`：避免已有 `WECHAT_CHANNELS_KEYSTREAM_API_URL` 的服务器升级后被忽略 sidecar（架构师 P1 意见）。未配置 sidecar 时实际行为就是 `local_wasm`。
- 未知模式值 → 抛配置错误，提示合法取值。

**local_wasm 执行器设计（架构师 P0 修订：Playwright sync API 线程亲和）**：

- **专属线程**：模块级 `ThreadPoolExecutor(max_workers=1, thread_name_prefix="wechat-wasm-keystream")`。Playwright 的 `sync_playwright().start()`、`chromium.launch()`、页面创建、`page.evaluate()` 全部在该 executor 的同一个工作线程内完成；任何调用线程（worker 线程、API 线程、测试线程）都通过 `executor.submit(fn, decode_key).result(timeout=…)` 提交并取回结果。**禁止**把 page/playwright 对象跨线程传递，也不使用全局 `Lock` 包裹跨线程共享对象。
- 首次任务惰性启动（在工作线程内）：
  1. 调用 `install_playwright_windows_path_fix()`（`src/utils/playwright_driver.py`，确保独立 worker 进程同样生效）；
  2. `sync_playwright().start()` → `chromium.launch(headless=True)`（复用桌面已打包的 Chromium）；
  3. 打开页面：用 `page.route()` 本地 fulfill（spike 已确认兼容），不依赖 AINews HTTP 服务是否在跑。约定内部假域名 `http://wechat-decrypt.local/worker.html`，`page.route("http://wechat-decrypt.local/**", handler)` 从解析到的资产目录读文件返回，设置正确 `Content-Type`（`.js` → `text/javascript`，`.wasm` → `application/wasm`，`.html` → `text/html`）；对其它请求一律 `abort`；worker 页必须按 spike 契约设置 `window.VTS_WASM_URL='http://wechat-decrypt.local/wasm_video_decode.wasm'` 与 `window.MAX_HEAP_SIZE=33554432`，再加载 `wasm_video_decode.js`；
  4. `page.wait_for_function("typeof Module !== 'undefined' && typeof Module.WxIsaac64 !== 'undefined'", timeout=60_000)`。
- 每次生成：`page.evaluate("(k) => window.generateKeystream(k)", decode_key)`（带 30s 超时）→ `base64.b64decode` → **严格校验 `len(keystream) == KEYSTREAM_SIZE`（131072），不等即抛 `KeystreamUnavailableError`，严禁截断或补零**（架构师 P1 意见）。`worker.html` 的 `generateKeystream` 按 spike 契约实现：`await new Module.WxIsaac64(String(decodeKey))` → `await decryptor.generate(131072)` → `delete()`；`wasm_isaac_generate(ptr,size)` 回调内 `slice().reverse()` 存储。
- 失败恢复：页面已关闭或 evaluate 报 closed → 在同一工作线程内重建页面；浏览器进程崩溃 → 重新 `launch` 一次；连续失败抛出中文原因（资产缺失 / 浏览器启动失败 / WASM 加载超时 / 生成超时）。
- 总超时：单次 `get_keystream` 提交后最多等待 90s（启动 60s + 生成 30s 量级）；超时后标记当前 page/browser 不可用并在下一次调用重建，调用方收到 `KeystreamUnavailableError`。
- 生命周期：进程内常驻复用（AINews 其余 Playwright 使用也是按需启动/长驻模式）。提供 `shutdown_runner()`（关闭浏览器、结束 executor）供测试与进程退出清理。可选空闲回收列为非目标。
- **删除内存 LRU 缓存**：`decode_key` 每次 TikHub 响应都轮换，跨请求命中率接近 0，无收益（架构师 P2 意见）。同一 run 内的重复调用由解密流程自身避免。

**sidecar 模式**：沿用现有 `fetch_keystream_from_sidecar` 的请求与响应解析（兼容 `decode_key`/`decodeKey`、hex/base64/数组结构），移除 `build_keystream` 中“失败后回退纯 Python”的逻辑。

### 3. `decrypt.py` 改造

- `build_keystream` 改为委托 `keystream.get_keystream`；删除 `generate_keystream_local` 的“尝试 4 种格式+正反序返回第 1 个候选”逻辑。
- 保留 `xor_decrypt_prefix`、`is_likely_mp4`、`decrypt_wechat_channels_video` 的基本流程：
  - 输入已是 MP4 → 原样返回（幂等）；
  - 解密后 `ftyp` 校验失败 → 抛 `WechatChannelsDecryptError`，错误信息明确“`decode_key` 与视频不匹配或密钥流不兼容（模式=xxx）”；
  - `keystream[::-1]` 重试逻辑仅保留给 sidecar/兼容性场景，且重试前不得吞掉 `KeystreamUnavailableError`。
- `isaac64.py` 保留文件，但不被默认链路 import（惰性 import 仅用于 `python` 模式）。

### 4. 下载服务加固（`service.py`）

- **错误分类**（供雷达 run 的 `error_code` 使用）：

| 异常 | error_code | 用户提示要点 |
| --- | --- | --- |
| `KeystreamUnavailableError`（加载/启动/超时/资产缺失） | `keystream_unavailable` | 本地解密组件不可用；桌面端请检查安装完整性；服务器可配置 sidecar |
| `WechatChannelsDecryptError`（ftyp 校验失败等） | `decrypt_failed` | `decode_key` 与文件不匹配或密钥流不兼容 |
| `WechatChannelsDownloadError`（网络、HTTP、超限、重定向） | `download_failed` | 下载加密视频失败及 HTTP 状态 |
| 非法/非白名单媒体 URL | `media_url_rejected` | 媒体域名不受信任 |
| 详情无 media / 缺 decode_key | `invalid_detail` | 请重新搜索获取 exportId |

- **原子写缓存**：先写 `{file_id}.mp4.tmp` → `os.replace` 到 `{file_id}.mp4` → 再写 `{file_id}.json.tmp` → `os.replace` 到 `{file_id}.json`；meta 最后落盘。读取时同时校验 `meta.file_size == video_path.stat().st_size`，不一致视为缓存未命中并清理；任何一步失败清理临时文件。
- **元数据不变**：meta 仅存 `source, title, file_size, object_id, cover_url, cached_at, filename`；确认 `decode_key` / `media_url` 不在 meta、日志、DB。
- **缓存清理**：在 `process_one_pending_run` 的每日清理分支（与雷达 `purge_expired` 同处）调用 `purge_expired_cache_files()`，删除超过 `WECHAT_CHANNELS_CACHE_TTL`（默认 86400s）的 `.mp4` 与配套 `.json`，并清理超过 1 小时的残留 `.tmp`。清理与下载执行在同一个 worker 线程内串行（`_process_channel_radar_queue` 先处理 run 再清理），不会与活跃下载形成竞态；另以文件 mtime/cached_at 作为兜底判断。
- 大文件流式下载与内存峰值优化列为后续（当前保持 512MB 上限）。

### 5. 雷达流程与前端

- `video_download` run 语义不变：**必须同一 run 内先 fresh detail 再下载解密**（TikHub 每次响应轮换 URL 与 decode_key，这是上游 README 强调的最常见失败原因）。
- `_finish_error` / `error_code` 映射：`prepare_download_for_detail` 抛出的分类异常映射到上表 `error_code`；`charge_state` 保持 TikHub 已计费的 `unconfirmed`/`estimated`（下载失败不等于不扣费）。
- `enqueue_video_download`：
  - 缓存存在且未过期 → 直接返回链接（现有）；
  - 缓存 expired / 被清理 → 重新入队（现有逻辑已支持，补测试）；前端「再次下载」在 `GET /runs` 无 `download_url` 时展示为「重新下载」。
  - `exportId` 缺失或详情失败 → 现有中文提示保留，并补充：“搜索的 exportId 为短时引用，请重新搜索后再下载”。
- 可观测性：`get_keystream_status()` 合入 `GET /api/channel-radar/pilot/providers`（或 settings 的公开字段）：
  ```json
  "keystream": {
    "mode": "auto",
    "effective_mode": "local_wasm",
    "wasm_assets_ready": true,
    "wasm_asset_dir": "D:/git/AINews/static/wechat-decrypt",
    "playwright_importable": true,
    "sidecar_configured": false
  }
  ```
  不暴露任何密钥；不在状态接口中启动浏览器（只做文件存在与 import 检查）。
- 设置弹窗增加只读状态行：“解密：本地官方 WASM（就绪）”/“未就绪：缺少 …”。
- 前端错误展示：run.error_message 已是中文；下载按钮提示补充“下载会调用一次 TikHub 详情（计费），缓存有效期内重下免费”。

### 6. 配置

`services/wechat_channels_download/settings.py` 新增：

```python
def get_keystream_mode() -> str:
    # 默认 "auto"（配了 sidecar URL 用 sidecar，否则 local_wasm）
    # 合法值 auto | local_wasm | sidecar | python；非法值抛错
```

`.env.example` 补充（保留已有 `WECHAT_CHANNELS_KEYSTREAM_API_URL` 注释）：

```env
# 密钥流模式：auto（默认：配了 sidecar URL 用 sidecar，否则 local_wasm）| local_wasm | sidecar | python
# WECHAT_CHANNELS_KEYSTREAM_MODE=auto
# 可选 sidecar：docker run -d -p 3000:3000 --shm-size=2gb evil0ctal/wechat-decrypt-api:latest
# WECHAT_CHANNELS_KEYSTREAM_API_URL=http://127.0.0.1:3000
```

新增 `docs/wechat-channels-download.md`：两种形态部署说明、费用/缓存规则、常见错误、样本验证方法、合规提示。

### 7. 安全与隐私

- `decode_key` 与媒体 URL 只存在于内存；禁止进入日志、run `input_json`/`result_summary_json`、观测 `source_refs_json`、缓存 meta。
- worker 页只允许加载 `wechat-decrypt.local` 下的本地资产；对其它请求一律 abort，禁止外网访问。
- Chromium 使用临时/默认无持久化上下文（`browser.new_context()`，不落用户数据）。
- 下载侧保持现有腾讯/微信 CDN 白名单（`qq.com`、`qpic.cn`、`weixin.qq.com`）、HTTPS 强制、重定向逐跳校验、512MB 上限、签名 token TTL。
- 记录 WASM 资产 sha256，README 标明来源与 MIT 许可（上游仓库）；WASM 文件本体来自微信官方 CDN v1.2.46。采用方案 B 时，下载后必须校验 sha256，不符即拒绝并报 `keystream_unavailable`。

### 8. 部署与桌面打包

- 开发/服务器：`requirements.txt` 已含 `playwright==1.62.0`；首次需 `playwright install chromium`（沿用 AINews 现有安装流程与 `src/utils/playwright_driver.py` 修复）。
- 桌面端：`desktop/scripts/install-playwright-chromium-cn.py` 已打包 Chromium；`Config.ROOT_DIR / "static"` 是现有页面/字体资源的解析方式（`src/utils/paths.py:get_resource_dir()`，冻结包通过 `AINEWS_RESOURCE_DIR`/`sys.frozen`），确认 `static/wechat-decrypt/*` 进入便携包并在构建产物中验证存在（方案 B 则确认首次下载写入 `Config.DATA_DIR`）。
- sidecar 可选部署：上游 `api-service`（Docker 镜像 `evil0ctal/wechat-decrypt-api`）；`sidecar`/`auto` 模式使用。

## 测试与验收

### 测试计划

1. **真实样本解密集成测试**（`@pytest.mark.wasm_integration`，不 mock 解密）：
   - fixture：`tests/fixtures/wx_encrypted_prefix.bin` = 上游 `wx_encrypted.mp4` 前 131,072 字节（README 说明来源），常量 `decode_key = "2136343393"`；另用合成 256KB 数据（128KB 密文前缀 + 随机明文尾部）验证尾部不被改动；
   - 断言 `decrypt_wechat_channels_video(prefix, "2136343393")` 结果 `[4:8] == b"ftyp"`，且与正确文件头一致；并断言生成的 keystream sha256 等于 M0 基线 `49b96d6fc75ba5215fbb773ce98f6b20f6441a7ac40abc9582b1e42c5f3cd9d8`；
   - 环境缺少 Chromium/WASM 时默认显式 `pytest.skip` 并打印原因；设置 `AINEWS_REQUIRE_WASM_TESTS=1` 时**缺环境直接 fail**，CI/发布验收必须带该变量跑通（架构师 P2）；
   - 用 14MB 完整 `wx_encrypted.mp4` 做一次人工/发布前校验（不进常规 CI），确认整文件播放与尾部一致；
   - 该测试同时覆盖 `local_wasm` provider 的页面加载、WASM 初始化、反转与 XOR 全链路。
2. **keystream 模式单测**：`get_keystream_mode` 解析与非法值报错；`build_keystream` 分发；无静默回退（local_wasm 抛错时结果为 `KeystreamUnavailableError`）；长度不等于 131072 视为错误而非截断/补齐。
3. **sidecar 兼容测试**：沿用现有 `_parse_keystream_payload` 场景（hex/base64/数组），加 `KeystreamUnavailableError` 映射。
4. **失败分类单测**：ftyp 校验失败 → `decrypt_failed`；非法域名 → `media_url_rejected`；资产缺失 → `keystream_unavailable`；WASM 长度不符 → `keystream_unavailable`。
5. **缓存**：原子写入（模拟中途失败不留半成品；meta.file_size 不一致视为未命中）；`purge_expired_cache_files` 删除过期 `.mp4/.json` 与残留 `.tmp`；过期后 `enqueue_video_download` 重新入队。
6. **雷达端到端**（TestClient + SQLite 临时库 + fake TikHub + 本地 mock media + 固定 keystream）：入队 → worker 执行 → run 摘要含 `file_id` → `GET /api/wechat-channels/files/{token}` 返回 MP4 字节；第二次下载命中缓存不产生新 run；`GET /providers` 返回 `keystream` 状态块。
7. **前端静态断言**（沿用 `tests/test_channel_radar_pilot.py` 风格）：下载按钮提示含费用说明；无 `download_url` 时显示「重新下载」。
8. **线程模型单测**：从两个不同调用线程交替调用 `get_keystream`（用 fake executor 或真实 spike 脚本），确认所有 Playwright 操作都在同一个工作线程执行。
9. **纯 Python parity 测试**：可选，仅当修复 `isaac64.py` 时启用；当前预期失败或 skip，并记录为技术债。

### 验收标准（DoD）

- [x] **资产来源已确认**（方案 B：官方 CDN 首次下载 + sha256 钉死校验），sha256 与 README 记录一致。
- [x] **M0 spike 结论已写入本 spec**（WxIsaac64 契约、route fulfill 兼容性、keystream 基线）。
- [x] 官方样本集成测试在 `AINEWS_REQUIRE_WASM_TESTS=1` 下通过（`local_wasm`，不配置 sidecar）。
- [ ] 雷达页面在未配置 sidecar 时点击「下载视频」能得到可播放 MP4（真实 TikHub 详情数据）。**本机未配置 `TIKHUB_API_KEY`，真实 TikHub 端到端下载未执行**；`tests/test_channel_radar_download_e2e.py` 已用 fake TikHub + 本地 mock media + 固定 keystream 覆盖同一链路（API → worker → signed 文件 → 缓存二次命中），真实调用待配置 Key 后验证。
- [x] `WECHAT_CHANNELS_KEYSTREAM_MODE=sidecar` 时仍通过上游 `/api/keystream` 成功解密。2026-12-25 本机启动上游 `api-service` v2.1.0（Node 20 + Playwright 1.62.0 + Chromium）验证：密钥流长度 131072、sha256 等于基线、官方样本解出 `ftyp`；`@pytest.mark.sidecar_integration` 回归测试通过（`AINEWS_SIDECAR_TEST_URL=http://127.0.0.1:3100`），默认无 URL 时显式 skip。
- [x] 失败场景给出对应 `error_code` 与中文提示；不存在静默使用纯 Python 兜底的路径；长度不符不静默截断/补齐。
- [x] 缓存、日志、DB、观测与 run 记录中不出现 `decode_key` 与媒体 URL。已复查全部日志调用点，并补日志/异常脱敏测试（媒体域名拒绝与网络错误均不回显 path/query/token/decode_key；端到端测试捕获 loguru 输出、DB 行、run 摘要与缓存 meta 均无敏感值；TikHub provider 侧日志由既有 `test_tikhub_response_shape_logging_omits_payload_values` 覆盖）。
- [x] 桌面打包产物包含所需资产（或首次获取流程验证通过）；`pytest` 新增/相关测试通过。`stage-app-bundle-copy.ps1` 复制整个 `static/`（含 `static/wechat-decrypt/worker.html`）；新增 `desktop/scripts/verify-wechat-decrypt-assets.py` 并在 `build-release.ps1` / `build-release-fast.ps1` 构建期强制校验（缺 worker、worker 关键标记缺失或误打包 WASM 二进制即失败）；`tests/test_wechat_channels_desktop_packaging.py` 实际执行 staging 脚本并验证冻结布局下首次下载写入 `DATA_DIR/wechat-decrypt`。本次未重跑完整 NSIS 安装包构建。相关测试 85 passed + 1 skipped（sidecar 门控默认 skip，带 `AINEWS_SIDECAR_TEST_URL` 单跑通过）。
- [x] `.env.example` 与 `docs/wechat-channels-download.md` 更新（补充 M3 验证命令与桌面打包核对说明）。

## 实施分解

| 阶段 | 内容 | 产出 |
| --- | --- | --- |
| M0 前置（✅ 部分完成，2026-12-25） | 确认资产来源=方案 B；Playwright route fulfill + `WxIsaac64` 接口 spike（`scripts/spike_wasm_keystream.py`，全部通过）；固化 keystream 基线 sha256；工作区提交策略待确认 | 资产/线程/route fulfill 阻塞项清零；仅剩提交策略待确认 |
| M1 核心可用（✅ 完成，2026-12-25） | 落地 `static/wechat-decrypt/worker.html` + README；实现 `keystream.py`（首次 CDN 下载 + sha256 钉死、专属线程执行器/代际隔离、模式分发、严格长度、JS/总超时、catch-all 路由 abort、状态诊断）+ `errors.py`；改造 `decrypt.py`/`service.py`/路由；新增 28 单测 + 2 真实集成测试（`AINEWS_REQUIRE_WASM_TESTS=1` 通过）、fixture 与 README | 官方样本真实解密通过；code review P0/P1 已修复 |
| M2 雷达闭环（✅ 完成，2026-12-25） | 错误分类映射到 run；原子缓存写入与一致性校验；缓存清理；`keystream` 状态暴露到 `/providers` 与设置弹窗；前端文案；配置/文档 | 下载/重下/错误提示完整 |
| M3 验证加固（✅ 完成，2026-12-25） | 雷达下载端到端测试（fake TikHub + 本地 mock media + 固定 keystream，覆盖 API→worker→signed 文件→缓存命中与日志/DB/缓存脱敏）；真实 sidecar 回归（上游 `api-service` v2.1.0 实测 + `@pytest.mark.sidecar_integration` 门控测试）；桌面打包校验（`verify-wechat-decrypt-assets.py` 接入构建脚本 + staging/冻结布局测试）；日志脱敏复查与补充测试；code review | 85 passed（+ sidecar 门控单跑通过）；仅剩真实 TikHub Key 点击下载的人工验收 |

## 风险与待确认

1. **WASM 资产再分发合规（P0，已解决）**：已确认采用方案 B——不把微信二进制提交进仓库/发行包；Python 侧首次从官方 CDN 下载到 `DATA_DIR/wechat-decrypt/` 并校验 sha256（pin 见 §组件 1）。CDN 当前可达且内容与上游一致。
2. **Playwright 资源与并发（已设计缓解）**：`local_wasm` 常驻 headless Chromium 约 100MB 级内存与首次启动耗时；已通过专属线程 + 串行队列 + 总超时控制（spike 实测 ready 0.32–0.39s、generate 12–15ms、整会话 1.6–2.5s）。与发布模块的浏览器会话是独立 Playwright 实例；需确认 `playwright_driver` 修复同样作用于独立 worker 进程。
3. **route fulfill 的兼容性（已由 M0 spike 验证通过）**：`page.route("http://wechat-decrypt.local/**")` fulfill `application/wasm`/`text/javascript` 可正常初始化 WASM 并生成密钥流；无需 HTTP 路由回退。
4. **工作区状态**：雷达后端（`services/channel_radar/`、`api/routes/channel_radar_routes.py`、`config/channel_radar.yaml`）与 `services/wechat_channels_download/` 改动尚未提交，本次改动应与其同批提交还是分开，需确认。
5. **阶段一范围冲突**：既有阶段一设计写“不下载视频、结果页不提供下载按钮”，实现已包含下载能力；本 spec 默认视为已批准的扩展，建议同步更新阶段一设计或另立说明。
6. **下载阻塞 worker**：`video_download` 同步占用 ingestion worker 队列；本次加总体超时与错误信息，线程隔离列为后续。

## 架构师评审记录（2026-12-25）

评审方式：`@architect` 只读评审本 spec，已按意见修订为 v2。

| 级别 | 评审意见 | 处置 |
| --- | --- | --- |
| P0 | 官方 WASM 是微信专有二进制，上游 MIT 不覆盖再分发；入库/入包另有合规风险 | 已在 §组件 1 增加方案 A/B 与「M1 前确认、未决不提交二进制」；DoD/M0 增加确认项 |
| P0 | Playwright sync API 有线程亲和性，模块级单例 + Lock 跨线程复用会崩溃/挂死 | 改为专属 `ThreadPoolExecutor(max_workers=1)`，全部 Playwright 操作在同一工作线程执行，外部仅 submit+timeout；新增线程模型测试 |
| P1 | 默认改 `local_wasm` 会使已配置 sidecar URL 的部署升级失效 | 默认改为 `auto`（有 sidecar URL 用 sidecar，否则 local_wasm） |
| P1 | `WxIsaac64` 接口/时序、route fulfill 兼容性未证实；长度不符不应静默截断/补齐 | 新增 M0 spike 任务与契约固化；长度严格等于 131072，否则报错 |
| P1 | 迁移兼容 | 同上，`get_keystream_mode` 默认 `auto` + 状态返回 `effective_mode` |
| P2 | 集成测试缺 Chromium 即 skip，CI 可空过；仅测 128KB 前缀；缓存半成品/清理竞态/冻结路径未设计 | 新增 `AINEWS_REQUIRE_WASM_TESTS=1` 强制门；补充 256KB 合成尾部测试与 14MB 人工校验；缓存 meta 大小一致性 + 同线程清理；明确 `Config.ROOT_DIR`/`get_resource_dir()` 路径 |
| P2 | `decode_key` LRU 无收益 | 删除 LRU 缓存设计 |

评审结论：**可有条件进入 M1**——先完成 M0 spike，两项 P0（资产合规、线程模型）必须在 M1 内关闭，否则不进入 M2。

### M0 执行结果（2026-12-25）

- 资产来源已确认：**方案 B**（官方 CDN 下载 + sha256 钉死），CDN 可达，解压后 sha256 与钉死值一致。
- Spike 脚本：`scripts/spike_wasm_keystream.py`（缓存与报告在 `data/wechat-decrypt-spike/`）；验证 route fulfill、`Module.WxIsaac64` 契约、专属线程模型、keystream 基线、官方样本前 128KB 与 14MB 完整文件解密全部通过。
- 两项 P0 状态：资产合规已闭环（方案 B）；Playwright 线程模型已在 spike 中验证，正式实现需在 M1 补齐线程模型单测。
- 进入 M1 前仅剩：工作区提交策略确认（是否与未提交的雷达后端同批提交）。

### M1 执行结果（2026-12-25）

实现：`services/wechat_channels_download/{keystream.py,errors.py,decrypt.py,service.py}`、`static/wechat-decrypt/{worker.html,README.md}`、`api/routes/wechat_channels_download_routes.py`、`.env.example`、`pytest.ini`、`tests/test_wechat_channels_keystream.py`、`tests/fixtures/wechat_channels/`。

测试：28 个单测通过；`AINEWS_REQUIRE_WASM_TESTS=1 pytest -m wasm_integration` 2 个真实集成测试通过（基线 sha256 一致）；既有 `test_wechat_channels_download_api.py`（9）与 `test_channel_radar_pilot.py` 通过。

@code-reviewer 评审修复记录：
- P0：超时后跨线程破坏状态/泄漏线程 → 改为“执行器代际 + `_WasmSession`”模型，旧代对象只由旧线程持有；`_abandon_generation` 丢弃整代；`shutdown` 有界回收；`generate` 锁获取带超时；新增超时→恢复测试。
- P1：路由改 `**/*` catch-all + `urlsplit` 精确同源校验，非本地请求一律 abort；`worker.html` 加 20s JS 级超时，内部超时之和小于外层 90s，重试按剩余预算判断；异常抽到 `errors.py` 且 `KeystreamUnavailableError(WechatChannelsDecryptError)`，`service.py` 先原样透传，包装异常带 `code`；资产写盘 `OSError` 统一转 `KeystreamUnavailableError`；sidecar 错误不回显响应体/URL 细节；临时文件名唯一化 + 流式限大小读取。
- P2/P3：状态诊断校验 sha256；测试补超时恢复、`_decode_result` 负例、python 告警、sidecar 脱敏、路由 503、磁盘/体积异常；集成夹具优先复用已有缓存；`worker.html` delete 失败 `console.warn`；spike 报告不再明文输出 decode_key。

### M2 执行结果（2026-12-25）

实现：
- 缓存加固（`services/wechat_channels_download/{service.py,tokens.py}`）：`_store_cached_video` 原子写视频+meta（`.tmp` + `fsync` + `os.replace`，失败清理并抛 `WechatChannelsDownloadError(code="cache_write_failed")`）；`_load_valid_cache` 统一校验 TTL 与 `meta.file_size == 实际大小`，不一致视为未命中并删除；`purge_expired_cache_files()` 清理过期 `.mp4/.json`、过期孤立 `.json` 与超过 1 小时的 `.tmp`，接入 ingestion worker 每日清理分支（同线程串行调用）。
- 错误分类：`prepare_download_for_detail` 的分类异常（`keystream_unavailable` / `decrypt_failed` / `media_url_rejected` / `invalid_detail` / `download_failed` / `cache_write_failed`）经 `_finish_error` 写入 run 的 `error_code`；`charge_state` 保持已计费状态。
- 可观测性：`GET /api/channel-radar/pilot/providers` 返回 `keystream` 诊断块（不启动浏览器）；设置弹窗新增只读状态行（就绪 / 缺少资产 / 未安装 Playwright / sidecar 已配置等）。
- 前端：`list_runs` 为 `video_download` run 暴露 `observation_id`；缓存已过期（无 `download_url`）的成功下载 run 展示「重新下载」并重新入队；下载提示明确计费与缓存有效期内重下免费；`enqueue_video_download` 缺失 `exportId` 的提示补充“短时引用，请重新搜索”。
- 文档：新增 `docs/wechat-channels-download.md`（两种密钥流形态部署、环境变量、费用/缓存规则、错误码、验证方法、合规与隐私）。

测试：`tests/test_wechat_channels_download_cache.py`（原子写失败无残留、大小不一致丢弃、过期清理、错误分类）、`tests/test_channel_radar_debug.py`（run error_code 映射 5 例、「重新下载」observation_id、过期缓存重新入队）、`tests/test_channel_radar_pilot.py`（`/providers` keystream 诊断、设置弹窗状态、前端文案），与既有 wechat/radar 测试合计 41 个通过。
