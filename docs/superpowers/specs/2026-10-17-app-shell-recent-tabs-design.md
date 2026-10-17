# 应用外壳与最近标签

> 日期：2026-10-17  
> 状态：架构评审通过，已按评审改过  
> 范围：桌面与浏览器里的站内页面切换。登录页、引导页不在范围内。

## 目标

左侧导航仍然负责进入功能。顶部再加一排最近打开的页面，用来在已经打开的页面之间切换。

同一次使用里，切回某个标签不重新加载页面，滚动位置、筛选和未提交的输入还在。关掉应用或整个窗口重新打开之后，下次启动仍列出这些标签，但每一页只在再次被显示时加载一次。外壳上的强制刷新只重载当前标签。

## 已定决策

- 外壳固定，业务页放在隐藏的同域 iframe 里。切换标签只改变显示哪一个框。
- 同一路径只占一个标签。`/settings` 与 `/settings#render-templates` 是同一个标签。同一路径但查询串不同时，仍是这一个标签，并重新加载这一框。只是切回已经打开的标签时，不改地址、不重新加载。
- 最多 8 个标签。超出时关掉最久没有被激活的那个，不关当前正在看的。
- 标签可以关掉。只剩一个时不显示关闭按钮。
- 标签名单记在本机 `localStorage`。查询串不记。哈希记下来，只为了下次打开时回到同一小节。
- 启动时先加载上次正在看的那一页。其余标签点到时才加载。
- 强制刷新只刷新当前标签。
- 登录页、引导页不进外壳。

## 外壳

新增 `GET /app`，返回 `static/app_shell.html`。这一页只包含左侧导航、顶部标签栏和页面框，没有工作台自己的内容。

`main_entry_url` 的两处后端根地址都改为 `{base}/app`，包括 `dev_mode_enabled` 的提前返回。引导仍是 `{base}/onboarding.html`。`auth.html` 仍走 `http://tauri.localhost/auth.html`。

`api/routes/main_routes.py` 里现有的业务 HTML 路由保持原地址。顶层窗口打开它们时，由注入脚本跳进外壳。`open` 是百分号编码后的「路径 + 查询串 + 哈希」一整段：

```text
/app?open=<encodeURIComponent(pathname + search + hash)>
```

外壳只解码一次。`GET /app` 不走这条注入。登录、引导是单独的 `FileResponse`，不注入。`/static/*.html` 也不注入；站内链接继续用路由路径。

注入脚本是 `<head>` 之后的第一个同步脚本。顶层需要进外壳时，`replace` 之后立刻中止后续解析。`embed=1` 时它同步给 `<html>` 设 `data-embed=1`，再装上链接拦截，不跳去 `/app`。`window.top !== window.self` 时不要去 `/app`：框内若缺 `embed=1`，只把当前地址补上 `embed=1` 再 `replace`。外壳在 `load` 时只认补完参数后的业务路径。

`embed=1` 的页面不跑行业引导跳转。只有外壳上的侧栏可以把顶层窗口送到 `/onboarding.html`。引导结束后仍去 `/`，再由顶层跳转进入 `/app`。

允许进入外壳的路径就是这些 HTML 路由，外加别名：

| 路径 | 标签名 |
| --- | --- |
| `/` | 工作台 |
| `/ingestion-library` | 资讯库 |
| `/media-jobs` | 出片任务 |
| `/image-asset-library` | 配图素材库 |
| `/hot-radar` | 热榜雷达 |
| `/pattern-lab` | 打法学习 |
| `/viral-ref` | 爆款拆解 |
| `/video-maker` | 视频制作 |
| `/github-video-maker` | GitHub |
| `/digital-human` | 数字人 |
| `/scrape` | 内容抓取 |
| `/publish-center` | 发布设置 |
| `/publish-accounts` | 账号绑定 |
| `/publish-queue` | 发布队列 |
| `/publish-metrics` | 已发布数据 |
| `/publish-comments` | 评论管理 |
| `/candidate-pool` | 候选池 |
| `/settings` | 系统配置 |
| `/model-settings` | 归一成 `/settings` |
| `/video-editor3` | 视频编辑 |
| `/system-logs` | 系统日志 |
| `/design-system` | 设计系统 |

不在表里的地址（接口、静态资源、登录、引导）不拦截。

## 标签栏

标签栏是外壳里的 `#app-tab-bar`，按当前展开的侧栏宽度贴在内容区顶上。现有 720px 断点下，导航改为文档流，标签栏全宽，框接在下面。不依赖 `nav-collapsed`。

每个标签显示名字和关闭按钮。当前标签高亮。顺序按打开先后，激活不改变顺序。关掉当前标签后，激活它右侧的标签；它已经是最右一个时，激活左侧那个。关掉非当前标签不改变正在显示的页。现有侧栏里 `display: none` 的 `.nav-top-bar` 是另一套全量快捷链接，这次不启用它。

外壳上的侧栏、品牌、设置、垂类芯片、用户菜单里的站内链接，以及隐藏的 `.nav-top-bar`，都走 `shell.open`，禁止 `location.assign`。侧栏高亮用当前标签的路径，不用外壳自己的 `/app`。

业务页里的链接拦截只放在注入的同步脚本里：同域、允许表内、普通左键、无 `target=_blank`、非下载，则 `postMessage({ type: "ainews-open", href })`。`app_nav.js` 不拦截框内链接。

只改哈希、路径不变、且目标是已加载的设置框时，写该框的 `location.hash`，不新建标签，也不整页重载。已加载的设置框在 `hashchange` 时自己切换小节；这次给 `settings_tabs.js` 补上该监听。其它业务页没有哈希路由。设置页点击小节时不写哈希，因此持久化的哈希是框地址上的哈希，不是用户最后点的那一节。

路径相同但查询串不同时，仍是同一个标签，并把该框的地址换成新的路径、查询串、`embed=1` 和哈希，从而重新加载这一框。查询串仍不写入持久化名单。切到已加载标签再切回来，不改地址，因此滚动和未提交输入还在。

框导航到允许表之外的地址时，外壳不改标签路径，也不把外壳自己送走。下载类请求留在该框。若框最后停在非业务文档上，下次再显示这个标签时按名单里的路径重新加载。

## 页面框

每个已加载的标签对应一个 iframe，地址是 `path + ?embed=1 + hash`。第一次打开时如果用户带来了查询串，第一次的地址带上该查询串和 `embed=1`。查询串不写入持久化名单，重启后只按路径和哈希加载。

未加载的标签只有名字，没有 iframe。点到时创建并显示。已经加载的标签留在文档里：非当前框用铺满内容区的绝对定位，加上 `visibility: hidden` 和 `inert`，不用 `hidden` 属性。外壳页面不用业务页那份 `body.app-page` 左内边距。框自己贴在侧栏右侧、标签栏下方，外壳文档不滚动。

`embed=1` 时由注入脚本设置 `data-embed=1`。`app_nav.js` 不负责这个属性，并且在 `embed=1` 时不绘制左侧导航。现有 CSS 已经会藏掉 `#app-nav-root`。业务页因此不会出现第二套侧栏。

桌面接口只在顶层 webview 上。框内脚本要调用时用 `window.top.__TAURI__`。设置页的检查更新和视频渲染器属于这类调用。外壳不用代为转发。

外壳的「强制刷新」只针对当前框：先按现有逻辑清 Cache Storage，再给该框地址加上 `_refresh` 后加载。不刷新外壳，其它框不动。

## 持久化

键名 `ainews.openTabs.v1`。值：

```json
{
  "active": "/media-jobs",
  "tabs": [
    { "path": "/media-jobs", "hash": "", "label": "出片任务", "activatedAt": 0 }
  ]
}
```

`path` 是归一后的路径（`/model-settings` 写成 `/settings`，去掉末尾斜杠）。`activatedAt` 是该标签最后一次被显示的时间，用来淘汰。

读写失败、JSON 损坏、或出现不在允许表里的路径时，丢掉坏数据，只保留这次要打开的那一页。

淘汰发生在打开第 9 个不同路径之前：在非当前标签里删掉 `activatedAt` 最小的，并移除它的 iframe。

## 模块

- `static/js/shared/tab_session.js`：纯函数。打开、激活、关闭、淘汰、归一路径、从存储恢复。不碰 DOM。浏览器挂到 `window.AinewsTabSession`，Node 用 `module.exports`。
- `static/js/shared/app_shell.js`：只在 `/app` 运行。读 `open` 查询参数，渲染标签栏，创建和显示 iframe，把名单写回 `localStorage`，接收框内消息。
- `static/js/shared/app_nav.js`：外壳里的侧栏、品牌、设置、垂类芯片和用户菜单改为 `shell.open`。`embed=1` 时不渲染导航，也不做行业引导跳转。不拦截框内链接。
- `static/css/app_shell.css`：标签栏和页面框的位置。框填满标签栏以下、侧栏以右的区域。
- `api/routes/main_routes.py`：`GET /app`，以及向业务 HTML 注入跳转脚本。
- `desktop/src-tauri/src/lib.rs`：`main_entry_url` 两处主界面地址改为 `/app`。
- `static/js/settings_tabs.js`：监听 `hashchange` 并切换小节。
- `static/js/shared/theme.js`：已加载的框监听 `storage`，按 `ainews-theme` 给自己的 `<html>` 设置 `data-theme`。

框与外壳的消息只有一种：`{ type: "ainews-open", href: "/settings#render-templates" }`。外壳忽略其它 `type`，并只接受来自同页 iframe 的 `contentWindow`。

## 错误

- 框加载失败（网络或 4xx/5xx）：标签留着，框内显示浏览器自己的错误页。用户可以点强制刷新重试。外壳不因此关掉标签。
- `open` 缺失、解码失败或不在允许表：从 `ainews.openTabs.v1` 恢复并显示其中的 `active`。存储也不可用时才打开 `/`。`open` 合法时并入已恢复的名单并激活：同路径只激活并更新哈希；查询串只放进这一次的框地址，不写回名单。
- 存储里的 `active` 不在 `tabs` 里：改看名单中的最后一项。

## 测试

`tab_session.js` 的纯函数用 Node 断言，由 `tests/test_tab_session.py` 调起。覆盖：同路径合并、哈希更新不新增标签、关闭最后一个被拒绝、第 9 个打开时淘汰最久未激活且不是当前页的标签、坏 JSON 得到空会话、`/model-settings` 归一成 `/settings`。

路由测试确认 `GET /app` 返回外壳页且不含跳转注入，业务页 HTML 含跳转脚本，`?embed=1` 的注入脚本自己会 return。桌面入口的两处主 URL（含 dev 模式提前返回）都以 `/app` 结尾。另覆盖：`open` 百分号编码后查询串和哈希都留在同一段里；缺 `open` 时恢复存储中的 `active`。

浏览器里再确认三条：从侧栏打开第二页后切回第一页，滚动还在；重启外壳后名单还在，未点过的标签还没有 iframe；强制刷新后只有当前框重新加载。

## 不在这次

- 不把登录、引导放进标签。
- 不在重启后恢复查询串或未提交表单。那些只在同一次使用的活框里存在。
- 不改各业务页的内部布局，除了嵌入时不画侧栏，以及设置页补上 `hashchange`。
- 不启用侧栏内部那条隐藏的全量快捷链接。外壳上的点击仍改成打开标签，避免它把外壳自己导航走。
- 主题键仍是 `ainews-theme`。外壳切换主题后，每个已加载的框监听 `storage` 并给自己的 `<html>` 设置 `data-theme`。这是外壳边界上的例外，不算改业务页布局。
