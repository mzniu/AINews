# 应用外壳与最近标签 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用固定外壳和同域隐藏 iframe 记住最近打开的站内页，同一次使用里切标签不重新加载。

**Architecture:** `tab_session.js` 只做名单运算。`/app` 外壳渲染标签栏和 iframe。业务 HTML 在 `<head>` 最前注入同步脚本：顶层窗口跳进外壳，框内则补 `embed=1` 并拦截站内链接。桌面主界面改为打开 `/app`。

**Tech Stack:** 现有 FastAPI HTML 路由、原生 JS、`localStorage`、Tauri 主窗口 URL、Node 断言、pytest。

## Global Constraints

- 同一路径一个标签。`/settings` 与 `/settings#render-templates` 是同一个标签。
- 同一路径但查询串不同：仍是这一个标签，并重新加载这一框。只切回已打开标签时不改地址。
- 最多 8 个。淘汰非当前标签里 `activatedAt` 最小的。
- 只剩一个标签时不显示关闭按钮。关掉当前标签后激活右侧，已是最右则激活左侧。
- 存储键 `ainews.openTabs.v1`。查询串不写入。哈希写入。
- 启动时只加载 `active`。其余标签点到时才创建 iframe。
- 非当前框用 `visibility: hidden` 和 `inert`，不用 `hidden` 属性。
- 强制刷新只重载当前框：先清 Cache Storage，再给该框地址加 `_refresh`。
- 登录页、引导页不进外壳。`auth.html` 仍走 `http://tauri.localhost/auth.html`。
- `embed=1` 的页面不跑行业引导跳转。框内禁止再跳去 `/app`。
- 桌面接口在框里用 `window.top.__TAURI__`。外壳不转发。
- 消息只有 `{ type: "ainews-open", href }`，且 `event.source` 必须是当前某个 iframe 的 `contentWindow`。
- 不启用侧栏里那条 `display: none` 的全量快捷链接，但外壳上的点击必须走 `shell.open`。

---

### Task 1: 标签名单纯函数

**Files:**
- Create: `static/js/shared/tab_session.js`
- Create: `tests/js/tab_session.test.js`
- Test: `tests/test_tab_session.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `normalizePath(pathname: string) -> string`
  - `isShellPath(pathname: string) -> boolean`
  - `labelFor(pathname: string) -> string`
  - `parseHref(href: string) -> { path, search, hash }`
  - `parseOpenParam(value: string | null) -> { path, search, hash } | null`
  - `emptySession() -> { active: "/", tabs: [] }`
  - `restoreSession(jsonText: string | null) -> { active, tabs }`
  - `openHref(session, href: string, now: number) -> { session, action: "show"|"load"|"hash"|"ignore", target }`
  - `closeTab(session, path: string) -> { ok: boolean, session }`
  - `frameSrc(path: string, search: string, hash: string) -> string`
  - `MAX_TABS = 8`
  - `STORAGE_KEY = "ainews.openTabs.v1"`
  - 浏览器：`window.AinewsTabSession`。Node：`module.exports`。

- [ ] **Step 1: Write the failing test**

`tests/js/tab_session.test.js`：

```javascript
const s = require("../../static/js/shared/tab_session.js");

function assert(cond, msg) {
  if (!cond) {
    console.error(msg);
    process.exit(1);
  }
}

assert(s.normalizePath("/model-settings") === "/settings", "alias settings");
assert(s.normalizePath("/media-jobs/") === "/media-jobs", "strip slash");
assert(s.normalizePath("/index.html") === "/", "index alias");
assert(s.isShellPath("/media-jobs") === true, "media jobs allowed");
assert(s.isShellPath("/onboarding.html") === false, "onboarding excluded");
assert(s.isShellPath("/api/health") === false, "api excluded");

const merged = s.openHref(s.emptySession(), "/settings#render-templates", 10);
assert(merged.action === "load", "first settings load");
const again = s.openHref(merged.session, "/settings#industry", 20);
assert(again.action === "hash", "settings hash is not a new tab");
assert(again.session.tabs.length === 1, "still one settings tab");
assert(again.session.tabs[0].hash === "#industry", "hash stored");

const shown = s.openHref(again.session, "/settings", 30);
assert(shown.action === "show", "empty search does not reload");

const reloaded = s.openHref(shown.session, "/settings?article_id=1", 40);
assert(reloaded.action === "load", "query reloads same tab");
assert(reloaded.session.tabs.length === 1, "query does not add a tab");
assert(!JSON.stringify(reloaded.session).includes("article_id"), "query is not persisted");

let session = s.emptySession();
for (let i = 0; i < 8; i += 1) {
  session = s.openHref(session, "/media-jobs?n=" + i, 100 + i).session;
  session = s.openHref(session, ["/", "/ingestion-library", "/hot-radar", "/scrape", "/video-maker", "/pattern-lab", "/viral-ref", "/digital-human"][i], 200 + i).session;
}
assert(session.tabs.length === 8, "cap stays 8");
assert(session.tabs.some((tab) => tab.path === "/digital-human"), "newest kept");
assert(session.active === "/digital-human", "active is newest");

const refused = s.closeTab({ active: "/", tabs: [{ path: "/", hash: "", label: "工作台", activatedAt: 1 }] }, "/");
assert(refused.ok === false, "cannot close last tab");

const two = s.openHref(s.openHref(s.emptySession(), "/", 1).session, "/media-jobs", 2).session;
const closed = s.closeTab(two, "/");
assert(closed.ok === true && closed.session.active === "/media-jobs", "close active activates the right neighbor");

assert(s.restoreSession("not-json").tabs.length === 0, "bad json is empty");
const restored = s.restoreSession(JSON.stringify({
  active: "/missing",
  tabs: [
    { path: "/media-jobs", hash: "", activatedAt: 5 },
    { path: "/onboarding.html", hash: "", activatedAt: 9 },
  ],
}));
assert(restored.tabs.length === 1 && restored.active === "/media-jobs", "drop unknown and fix active");

const decoded = s.parseOpenParam(encodeURIComponent("/ingestion-library?article_id=1&from=hot-radar#x"));
assert(decoded.path === "/ingestion-library", "open path");
assert(decoded.search === "?article_id=1&from=hot-radar", "open keeps both query pairs");
assert(decoded.hash === "#x", "open keeps hash");
assert(s.frameSrc("/media-jobs", "?job_id=9", "#logs") === "/media-jobs?job_id=9&embed=1#logs", "frame src");

console.log("tab_session ok");
```

`tests/test_tab_session.py`：

```python
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_tab_session_node():
    subprocess.check_call(["node", "tests/js/tab_session.test.js"], cwd=ROOT)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_tab_session.py -q`
Expected: FAIL because `static/js/shared/tab_session.js` does not exist.

- [ ] **Step 3: Write minimal implementation**

`static/js/shared/tab_session.js` 用 UMD 包装。`LABELS` 的键就是规格允许表，`/model-settings` 不在 `LABELS` 里，由 `normalizePath` 收成 `/settings`。`/index.html` 收成 `/`。

`openHref` 规则：

- 路径不在允许表：`action: "ignore"`，session 不变。
- 没有这个路径：`action: "load"`，追加标签，然后 `evict` 到 8 个。
- 已有这个路径且 `search` 非空：`action: "load"`，更新 `hash` 和 `activatedAt`，不把 search 放进 session。
- 已有这个路径、search 为空、路径是 `/settings` 且 hash 变了：`action: "hash"`。
- 其它已有路径：`action: "show"`，只更新 `activatedAt`。

`closeTab`：长度小于等于 1 时 `{ ok: false, session }`。否则删掉该路径。若删的是 active，用原数组里它的下一项，没有则用上一项。

`restoreSession`：JSON 失败、`tabs` 不是数组、或滤完为空，返回 `emptySession()`。丢掉不在允许表的路径。`active` 不在剩下的标签里时，用最后一项的 path。

`frameSrc`：把 search 解析成 `URLSearchParams`，强制 `embed=1`，再接上 hash。

`parseOpenParam(null | "" | 非法百分号)` 返回 `null`。合法时 `decodeURIComponent` 一次再 `parseHref`。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_tab_session.py -q`
Expected: PASS，输出含 `tab_session ok`。

- [ ] **Step 5: Commit**

```bash
git add static/js/shared/tab_session.js tests/js/tab_session.test.js tests/test_tab_session.py
git commit -m "feat: add pure session rules for recent page tabs"
```

---

### Task 2: `/app` 路由与业务页跳转脚本

**Files:**
- Create: `static/app_shell.html`
- Modify: `api/routes/main_routes.py`（`_read_static_html` 与新路由）
- Test: `tests/test_app_shell_routes.py`

**Interfaces:**
- Consumes: 允许表路径与 Task 1 的 `parseOpenParam` 编码约定
- Produces: `GET /app` 返回外壳 HTML。业务页 HTML 在 `<head>` 后第一个脚本带标记 `ainews-shell-boot`。外壳页、`/auth.html`、`/onboarding.html` 不含该标记。

- [ ] **Step 1: Write the failing test**

`tests/test_app_shell_routes.py`：

```python
from fastapi.testclient import TestClient

from web_server import app

client = TestClient(app)


def test_app_shell_page_has_tab_bar_and_no_boot_script():
    res = client.get("/app")
    assert res.status_code == 200
    assert 'id="app-tab-bar"' in res.text
    assert 'id="app-tab-frames"' in res.text
    assert "ainews-shell-boot" not in res.text


def test_business_page_boot_script_is_first_in_head():
    res = client.get("/media-jobs")
    assert res.status_code == 200
    text = res.text
    assert "ainews-shell-boot" in text
    head = text.split("</head>", 1)[0]
    assert head.index("ainews-shell-boot") < head.index("theme.js") or "theme.js" not in head
    assert "encodeURIComponent" in text
    assert "/app?open=" in text
    assert "window.top!==window.self" in text or "window.top !== window.self" in text
    assert "window.stop" in text


def test_dashboard_boot_script_precedes_theme():
    res = client.get("/")
    head = res.text.split("</head>", 1)[0]
    assert head.index("ainews-shell-boot") < head.index("/static/js/shared/theme.js")


def test_auth_and_onboarding_are_not_injected():
    auth = client.get("/auth.html")
    onboard = client.get("/onboarding.html")
    assert "ainews-shell-boot" not in auth.text
    assert "ainews-shell-boot" not in onboard.text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_app_shell_routes.py -q`
Expected: FAIL，`/app` 为 404，业务页没有 `ainews-shell-boot`。

- [ ] **Step 3: Write minimal implementation**

`static/app_shell.html` 先放最小外壳，Task 4 再补脚本行为。必须含 `app_nav.js`、`tab_session.js`、`app_shell.js`、`theme.js`、`app_shell.css`，以及：

```html
<body class="app-page app-shell">
  <div id="app-nav-root"></div>
  <div id="app-tab-bar" role="tablist" aria-label="最近打开"></div>
  <div id="app-tab-frames"></div>
</body>
```

`api/routes/main_routes.py`：

- 新增 `GET /app`，`_read_static_html("app_shell.html")`，不要注入脚本。
- `_read_static_html` 对其余页面调用 `_inject_shell_boot(html)`。
- 注入位置是第一个 `<head>` 或 `<head ...>` 结束符的紧后面。找不到 `<head>` 时插到文档最前。

注入脚本行为，压成一行也行，但必须满足：

```javascript
/* ainews-shell-boot */
(function () {
  var ALLOW = { "/":1, "/ingestion-library":1, "/media-jobs":1, "/image-asset-library":1, "/hot-radar":1, "/pattern-lab":1, "/viral-ref":1, "/video-maker":1, "/github-video-maker":1, "/digital-human":1, "/scrape":1, "/publish-center":1, "/publish-accounts":1, "/publish-queue":1, "/publish-metrics":1, "/publish-comments":1, "/candidate-pool":1, "/settings":1, "/video-editor3":1, "/system-logs":1, "/design-system":1 };
  function norm(path) {
    var p = path || "/";
    if (p.length > 1 && p.charAt(p.length - 1) === "/") p = p.slice(0, -1);
    if (p === "/model-settings") return "/settings";
    if (p === "/index.html") return "/";
    return p;
  }
  function withEmbed(url) {
    var u = new URL(url, location.href);
    u.searchParams.set("embed", "1");
    return u.pathname + u.search + u.hash;
  }
  if (window.top !== window.self) {
    if (new URLSearchParams(location.search).get("embed") !== "1") {
      location.replace(withEmbed(location.href));
      window.stop();
    }
    return;
  }
  if (new URLSearchParams(location.search).get("embed") === "1") {
    document.documentElement.setAttribute("data-embed", "1");
    document.addEventListener("click", function (event) {
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      var a = event.target && event.target.closest && event.target.closest("a[href]");
      if (!a || a.target === "_blank" || a.hasAttribute("download")) return;
      var url;
      try { url = new URL(a.href, location.href); } catch (e) { return; }
      if (url.origin !== location.origin || !ALLOW[norm(url.pathname)]) return;
      event.preventDefault();
      window.parent.postMessage({ type: "ainews-open", href: url.pathname + url.search + url.hash }, location.origin);
    }, true);
    return;
  }
  if (norm(location.pathname) === "/app") return;
  if (!ALLOW[norm(location.pathname)]) return;
  location.replace("/app?open=" + encodeURIComponent(location.pathname + location.search + location.hash));
  window.stop();
})();
```

框内缺 `embed=1` 时只补参数，不去 `/app`。顶层允许路径才 `replace` 到 `/app?open=`。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_app_shell_routes.py tests/test_tab_session.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add static/app_shell.html api/routes/main_routes.py tests/test_app_shell_routes.py
git commit -m "feat: serve the app shell and redirect top-level pages into it"
```

---

### Task 3: 桌面主界面打开 `/app`

**Files:**
- Modify: `desktop/src-tauri/src/lib.rs`（`main_entry_url`）
- Test: `tests/test_app_shell_routes.py` 追加源码断言

**Interfaces:**
- Consumes: 无
- Produces: `main_entry_url` 在 dev 模式提前返回和非引导返回两处都是 `{base}/app`。引导仍是 `{base}/onboarding.html`。`show_auth_page` 仍调用 `navigate_main_window_app(app, "auth.html")`。

- [ ] **Step 1: Write the failing test**

在 `tests/test_app_shell_routes.py` 增加：

```python
def test_desktop_entry_opens_app_shell():
    text = (ROOT / "desktop/src-tauri/src/lib.rs").read_text(encoding="utf-8")
    fn = text.split("fn main_entry_url", 1)[1].split("fn show_auth_page", 1)[0]
    assert fn.count('"/app"') >= 2
    assert "/onboarding.html" in fn
    assert "navigate_main_window_app(app, \"auth.html\")" in text
```

`ROOT = Path(__file__).resolve().parents[1]`。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_app_shell_routes.py::test_desktop_entry_opens_app_shell -q`
Expected: FAIL，`"/app"` 出现次数少于 2。

- [ ] **Step 3: Write minimal implementation**

在 `main_entry_url` 里把两处 `Ok(base)` / `return Ok(base)` 改成：

```rust
let shell = format!("{}/app", base.trim_end_matches('/'));
```

dev 分支 `return Ok(shell);`。非引导分支 `Ok(shell)`。引导分支保持 `format!("{}/onboarding.html", base.trim_end_matches('/'))`。不要改 `show_auth_page`。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_app_shell_routes.py::test_desktop_entry_opens_app_shell -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add desktop/src-tauri/src/lib.rs tests/test_app_shell_routes.py
git commit -m "feat: open the desktop window on the app shell"
```

---

### Task 4: 外壳标签栏与 iframe

**Files:**
- Create: `static/js/shared/app_shell.js`
- Modify: `static/css/app_shell.css`
- Modify: `static/app_shell.html`（确认脚本顺序：`theme.js`、`tab_session.js`、`app_nav.js`、`app_shell.js`）
- Test: `tests/js/tab_session.test.js` 已覆盖名单；本任务用浏览器手工步骤，不另写脆弱的 DOM 单测。

**Interfaces:**
- Consumes: `AinewsTabSession.openHref / closeTab / restoreSession / parseOpenParam / frameSrc / emptySession / STORAGE_KEY`
- Produces:
  - `window.AppShell.open(href: string)`
  - `window.AppShell.refreshActive()`
  - `window.AppShell.activePath() -> string`

- [ ] **Step 1: Write the failing source assertion**

在 `tests/test_app_shell_routes.py` 增加：

```python
def test_app_shell_script_keeps_frames_without_hidden_attribute():
    text = (ROOT / "static/js/shared/app_shell.js").read_text(encoding="utf-8")
    assert "AinewsTabSession.openHref" in text
    assert "AinewsTabSession.frameSrc" in text
    assert 'type !== "ainews-open"' in text or "ainews-open" in text
    assert "contentWindow === event.source" in text
    assert "dataset.stale" in text
    assert "inert" in text
    assert "visibility" not in text or "data-active" in text
    assert ".hidden" not in text
    assert "setActivePath" in text
    assert "caches.delete" in text
    assert "_refresh" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_app_shell_routes.py::test_app_shell_script_keeps_frames_without_hidden_attribute -q`
Expected: FAIL，`app_shell.js` 不存在。

- [ ] **Step 3: Write the shell controller**

`static/js/shared/app_shell.js` 只在 `location.pathname` 归一后为 `/app` 时执行。

启动：

1. `stored = restoreSession(localStorage.getItem(STORAGE_KEY))`。失败已由纯函数收成空会话。
2. `requested = parseOpenParam(new URLSearchParams(location.search).get("open"))`。
3. 没有合法 `requested` 时，若 `stored.tabs.length`，`session = stored`，只对 `session.active` 做一次 `openHref(session, activePath + storedHash, now)`，action 按 load 创建框（重启后的第一次显示）。
4. 有合法 `requested` 时，先 `session = stored`，再 `openHref(session, requested.path + requested.search + requested.hash, now)`。search 非空则 action 为 load。
5. 两者都没有可用标签时，`openHref(emptySession(), "/", now)`。
6. 用 `history.replaceState` 去掉地址栏上的 `open`，避免刷新外壳时再次套用旧查询串。名单仍在 `localStorage`。

渲染：

- `#app-tab-bar` 里每个标签是 `<button role="tab">` 加名字。多于一个时再加 `<button data-close>`。当前项 `aria-selected="true"`。
- 点击标签调用 `openHref(session, path + hash, now)`，action 应是 `show`（search 为空）。
- 点击关闭调用 `closeTab`。`ok === false` 时不做事。

iframe：

- `ensureFrame(path)` 创建 `<iframe data-path>`。已存在则复用。
- `action === "load"` 时 `iframe.src = frameSrc(path, search, hash)`。
- `action === "hash"` 且框已有 `contentWindow`：只设 `contentWindow.location.hash`。框还不存在时改作 load。
- `action === "show"`：不改 `src`。
- 当前框去掉 `inert`，`dataset.active = "1"`。其它框设置 `inert` 和 `dataset.active = "0"`。不要设 `hidden`。
- 每次 session 变化写入 `localStorage.setItem(STORAGE_KEY, JSON.stringify(session))`，并调用 `window.AppNav.setActivePath(session.active)`。Task 5 才提供这个函数。Task 4 里若 `AppNav.setActivePath` 还不存在，先判断再调用，避免外壳脚本在导航脚本之前执行时报错。`app_shell.html` 的脚本顺序必须是 `tab_session.js`、`app_nav.js`、`app_shell.js`，这样 Task 5 完成后高亮一定可用。

`load` 监听：

- 读 `iframe.contentWindow.location`。跨域或尚未可读则忽略。
- 路径不在允许表：给这个 iframe 记 `dataset.stale = "1"`，不改 session。下次 `show` 这个标签时若 `dataset.stale === "1"`，把 `src` 设回 `frameSrc(sessionTab.path, "", sessionTab.hash)` 并清掉 stale。
- 路径在允许表且和该框 `data-path` 不同：这是框内自己导航。调用 `openHref` 打开新地址。把这个 iframe 的 `data-path` 改成新路径。若新路径已经有另一个 iframe，删掉那个旧 iframe，留下刚刚导航完的这个。

消息：

```javascript
window.addEventListener("message", (event) => {
  if (event.origin !== location.origin) return;
  if (!event.data || event.data.type !== "ainews-open") return;
  const frames = document.querySelectorAll("#app-tab-frames iframe");
  const owned = [...frames].some((frame) => frame.contentWindow === event.source);
  if (!owned) return;
  AppShell.open(String(event.data.href || ""));
});
```

`refreshActive`：

```javascript
async function refreshActive() {
  if ("caches" in window) {
    const keys = await caches.keys();
    await Promise.all(keys.map((key) => caches.delete(key)));
  }
  const frame = document.querySelector('#app-tab-frames iframe[data-active="1"]');
  if (!frame) return;
  const url = new URL(frame.src, location.href);
  url.searchParams.set("_refresh", String(Date.now()));
  frame.src = url.pathname + url.search + url.hash;
}
```

外壳 `body.app-page.app-shell` 的 CSS：

```css
body.app-page.app-shell {
  padding: 0;
  overflow: hidden;
  height: 100vh;
}
.app-shell .app-tab-bar {
  position: fixed;
  z-index: 900;
  top: 0;
  left: var(--nav-width);
  right: 0;
  height: 40px;
  display: flex;
  gap: 4px;
  align-items: center;
  padding: 0 8px;
  overflow-x: auto;
  background: var(--nav-bg);
  border-bottom: 1px solid var(--nav-border);
}
.app-shell .app-tab-frames {
  position: fixed;
  top: 40px;
  left: var(--nav-width);
  right: 0;
  bottom: 0;
}
.app-shell .app-tab-frames iframe {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  border: 0;
  background: var(--color-bg);
}
.app-shell .app-tab-frames iframe[data-active="0"] {
  visibility: hidden;
  pointer-events: none;
}
@media (max-width: 720px) {
  body.app-page.app-shell { overflow: auto; height: auto; }
  .app-shell .app-tab-bar,
  .app-shell .app-tab-frames { left: 0; }
  .app-shell .app-tab-bar { position: sticky; }
  .app-shell .app-tab-frames { position: relative; top: 0; height: calc(100vh - 40px); }
}
```

不读取 `nav-collapsed`。

- [ ] **Step 4: 跑路由测试和名单测试**

用 Node 已有测试保证 `openHref` / `frameSrc`。外壳文件至少要能被路由测试看到 `#app-tab-bar`。再跑：

Run: `python -m pytest tests/test_app_shell_routes.py tests/test_tab_session.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add static/js/shared/app_shell.js static/css/app_shell.css static/app_shell.html
git commit -m "feat: keep recent pages alive in the app shell"
```

---

### Task 5: 侧栏改为打开标签

**Files:**
- Modify: `static/js/shared/app_nav.js`（`init`、`forceRefresh`、`bindDropdownActions`、`renderNav` 的当前路径）

**Interfaces:**
- Consumes: `window.AppShell.open`、`window.AppShell.refreshActive`、`window.AppShell.activePath`
- Produces: `window.AppNav.setActivePath(path: string)`。外壳在每次 session 变化后调用它，用来给侧栏打当前标签的高亮，而不是 `/app`。

- [ ] **Step 1: 嵌入页不画导航、不送去引导**

`init` 开头：

```javascript
if (document.documentElement.getAttribute("data-embed") === "1") {
  ensureFavicon();
  return;
}
```

`maybeRedirectIndustryOnboarding` 开头同样看到 `data-embed=1` 就 return。不要在嵌入页里 `location.href = "/onboarding.html"`。

- [ ] **Step 2: 外壳里的站内链接走 AppShell.open**

`renderNav` 使用 `activePathOverride || window.location.pathname` 计算高亮。新增：

```javascript
function setActivePath(path) {
  activePathOverride = path;
  const root = document.getElementById("app-nav-root");
  if (root) renderNav(root);
}
```

在 `#app-nav-root` 上捕获点击。外壳存在 `AppShell.open` 时，同域且 `AinewsTabSession.isShellPath` 的 `<a href>`：`preventDefault`，调用 `AppShell.open(pathname + search + hash)`。`/onboarding.html` 不是允许路径，保持默认跳转，让顶层窗口离开外壳。

`bindDropdownActions` 里 `location.assign(item.href)` 改为：若 `AppShell.open` 存在且目标是允许路径，调用 `AppShell.open`；否则保持 `location.assign`。

`forceRefresh` 改为：若 `AppShell.refreshActive` 存在则调用它并 return；否则保持现在的顶层 `location.replace`。

把 `setActivePath` 放进 `window.AppNav`。

- [ ] **Step 3: 跑已有导航测试**

Run: `python -m pytest tests/test_ui_p0_redesign.py tests/test_tab_session.py tests/test_app_shell_routes.py -q`
Expected: PASS。若某个测试锁死了 `app_nav.js` 里 `location.assign` 的旧字符串，只改测试所断言的行为说明，不要恢复顶层跳转。

- [ ] **Step 4: Commit**

```bash
git add static/js/shared/app_nav.js
git commit -m "feat: open sidebar links as shell tabs"
```

---

### Task 6: 设置哈希、主题和桌面接口

**Files:**
- Modify: `static/js/settings_tabs.js`
- Modify: `static/js/shared/theme.js`
- Modify: `static/js/settings_app_update.js`
- Modify: `static/js/settings_video_renderer.js`

**Interfaces:**
- Consumes: 外壳写入的 `location.hash`，以及外壳 `localStorage.setItem("ainews-theme", ...)`
- Produces: 设置页 `hashchange` 会点击对应的 `[data-tab]`。其它文档的 `storage` 事件会更新本页 `data-theme`。这两个设置脚本从 `window.top.__TAURI__` 取桌面接口。

- [ ] **Step 1: 设置页跟随 hashchange**

把 `settings_tabs.js` 末尾按 hash 点击的那串 `if` 收成一个函数：

```javascript
function showHash() {
  const hash = (location.hash || "").replace(/^#/, "");
  if (!hash) return;
  document.querySelector(`.settings-tab[data-tab="${hash}"]`)?.click();
}
showHash();
window.addEventListener("hashchange", showHash);
```

小节按钮自己的 click 逻辑不变，仍然不写 hash。这样持久化的哈希只来自框地址。

- [ ] **Step 2: 主题越过 iframe**

在 `theme.js` 的 `apply` 之后增加：

```javascript
window.addEventListener("storage", (event) => {
  if (event.key !== STORAGE_KEY) return;
  if (event.newValue !== "light" && event.newValue !== "dark") return;
  root.setAttribute("data-theme", event.newValue);
  document.querySelectorAll(".theme-toggle-btn[data-theme-set]").forEach((btn) => {
    const isActive = btn.getAttribute("data-theme-set") === event.newValue;
    btn.classList.toggle("is-active", isActive);
    btn.setAttribute("aria-pressed", isActive ? "true" : "false");
  });
});
```

不要在这个监听里再调用 `apply`，避免把同一个值写回 `localStorage`。

- [ ] **Step 3: 框内使用顶层 Tauri**

`settings_app_update.js` 和 `settings_video_renderer.js` 里每处 `window.__TAURI__` 改成：

```javascript
function ainewsTauriHost() {
  try {
    if (window.top && window.top.__TAURI__) return window.top;
  } catch (err) {
    /* cross-origin top is not our shell */
  }
  return window;
}
```

然后读 `ainewsTauriHost().__TAURI__`。不要改 `auth.js`。不要在外壳里转发命令。

- [ ] **Step 4: 源码断言**

在 `tests/test_app_shell_routes.py` 增加三个读取源码的测试：

- `settings_tabs.js` 含 `hashchange` 和 `data-tab=`
- `theme.js` 含 `addEventListener("storage"` 且键比较的是 `ainews-theme` 所在常量 `STORAGE_KEY`
- `settings_app_update.js` 与 `settings_video_renderer.js` 含 `window.top.__TAURI__`，且不再有裸的 `window.__TAURI__`（`window.top.__TAURI__` 除外）

Run: `python -m pytest tests/test_app_shell_routes.py tests/test_render_templates_ui.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add static/js/settings_tabs.js static/js/shared/theme.js static/js/settings_app_update.js static/js/settings_video_renderer.js tests/test_app_shell_routes.py
git commit -m "feat: keep settings hash, theme, and desktop APIs across shell frames"
```

---

### Task 7: 浏览器里核对三条路径

**Files:**
- 无新文件。不通过就回到 Task 4 或 Task 5 修。

**Interfaces:**
- Consumes: 已完成的 `/app`、注入脚本、`AppShell`

- [ ] **Step 1: 同一次使用里切回不刷新**

打开 `http://127.0.0.1:8088/app`（或当前后端端口）。从侧栏打开「资讯库」，把列表滚到中间。再打开「出片任务」，然后点顶部的「资讯库」。

Expected: 资讯库 iframe 的 `src` 不变，滚动位置还在。DOM 里两个 iframe 都在，非当前的没有 `hidden` 属性，有 `data-active="0"` 和 `inert`。

- [ ] **Step 2: 重启外壳后懒加载**

再打开「热榜雷达」。刷新 `/app` 这个顶层窗口。

Expected: 标签栏仍有工作台、资讯库、出片任务、热榜雷达。只有一个 iframe，对应当前标签。点一个还没加载的标签后，iframe 数量变成 2，地址带 `embed=1`。`localStorage["ainews.openTabs.v1"]` 里没有查询串。

- [ ] **Step 3: 强制刷新只打当前框**

点侧栏上的强制刷新。

Expected: 只有当前 iframe 的地址多了 `_refresh`。另一个已加载 iframe 的 `src` 不变。地址栏仍是 `/app`，不是业务页。

- [ ] **Step 4: 深链和设置小节**

在资讯库点一条会去 `/?article_id=` 或 `/ingestion-library?article_id=` 的链接。

Expected: 地址仍是外壳。对应标签只有一个，该框按新查询串重新加载，且带 `embed=1`。框内没有第二套左侧导航，也没有嵌套的 `/app`。

打开系统配置的「成片模板」。切走再切回，仍停在成片模板。顶层刷新外壳后，若该标签是 active，框地址的 hash 仍是进入时的 hash。设置页里再点「我的垂类」不会改 hash，这是规格允许的。

---

## Spec coverage

- 外壳、隐藏 iframe、一路径一标签、查询串重载、最多 8 个、关闭规则：Task 1、Task 4
- 注入脚本、框内补 `embed=1`、不去嵌套 `/app`、登录引导不注入：Task 2
- 桌面两处 `/app`、引导与登录不动：Task 3
- 懒加载、`visibility`/`inert`、强制刷新、框跑出允许表、消息来源：Task 4
- 侧栏、品牌、用户菜单、高亮、嵌入页不做引导：Task 5
- 设置 `hashchange`、主题 `storage`、`window.top.__TAURI__`：Task 6
- 浏览器三条确认：Task 7

## 不在这次

不要改登录页、引导页的内部流程，除了引导结束仍然去 `/`，再由注入脚本进入外壳。不要把查询串写进 `ainews.openTabs.v1`。不要恢复侧栏内部那条隐藏的全量链接。
