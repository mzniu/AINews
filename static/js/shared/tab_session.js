(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.AinewsTabSession = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const MAX_TABS = 8;
  const STORAGE_KEY = "ainews.openTabs.v1";
  const LABELS = {
    "/": "工作台",
    "/ingestion-library": "资讯库",
    "/crawl-jobs": "抓取任务",
    "/knowledge-graph": "知识图谱",
    "/media-jobs": "出片任务",
    "/image-asset-library": "配图素材库",
    "/bgm-library": "BGM 曲库",
    "/hot-radar": "热榜雷达",
    "/channel-radar": "视频号雷达",
    "/media-agent": "自媒体 Agent",
    "/pattern-lab": "打法学习",
    "/viral-ref": "爆款拆解",
    "/video-maker": "视频制作",
    "/github-video-maker": "GitHub",
    "/digital-human": "数字人",
    "/scrape": "内容抓取",
    "/publish-center": "发布设置",
    "/publish-accounts": "账号绑定",
    "/publish-queue": "发布队列",
    "/publish-metrics": "已发布数据",
    "/publish-comments": "评论管理",
    "/candidate-pool": "候选池",
    "/settings": "系统配置",
    "/video-editor3": "视频编辑",
    "/system-logs": "系统日志",
    "/design-system": "设计系统",
  };

  function normalizePath(pathname) {
    let path = String(pathname || "/");
    const query = path.indexOf("?");
    if (query >= 0) path = path.slice(0, query);
    const hash = path.indexOf("#");
    if (hash >= 0) path = path.slice(0, hash);
    if (path.length > 1 && path.endsWith("/")) path = path.slice(0, -1);
    if (path === "/model-settings") return "/settings";
    if (path === "/index.html") return "/";
    return path || "/";
  }

  function premiumJobId(pathname) {
    const path = normalizePath(pathname);
    const prefix = "/premium-video/";
    if (path.indexOf(prefix) !== 0) return "";
    const id = path.slice(prefix.length);
    if (!/^[A-Za-z0-9_-]{8,64}$/.test(id)) return "";
    return id;
  }

  function isShellPath(pathname) {
    return Object.prototype.hasOwnProperty.call(LABELS, normalizePath(pathname)) || premiumJobId(pathname) !== "";
  }

  function labelFor(pathname) {
    const path = normalizePath(pathname);
    if (premiumJobId(path)) return "自媒体 Agent";
    return LABELS[path] || path;
  }

  function parseHref(href) {
    const url = new URL(String(href || "/"), "http://ainews.local");
    return {
      path: normalizePath(url.pathname),
      search: url.search || "",
      hash: url.hash || "",
    };
  }

  function parseOpenParam(value) {
    if (value == null || value === "") return null;
    try {
      return parseHref(decodeURIComponent(value));
    } catch (err) {
      return null;
    }
  }

  function emptySession() {
    return { active: "/", tabs: [] };
  }

  function tabRecord(path, hash, activatedAt) {
    return {
      path: path,
      hash: hash || "",
      label: labelFor(path),
      activatedAt: Number(activatedAt) || 0,
    };
  }

  function evict(tabs, activePath) {
    const next = tabs.slice();
    while (next.length > MAX_TABS) {
      let victim = null;
      next.forEach(function (tab) {
        if (tab.path === activePath) return;
        if (!victim || tab.activatedAt < victim.activatedAt) victim = tab;
      });
      if (!victim) break;
      next.splice(next.indexOf(victim), 1);
    }
    return next;
  }

  function touch(tabs, path, hash, now) {
    return tabs.map(function (tab) {
      if (tab.path !== path) return tab;
      return tabRecord(path, hash, now);
    });
  }

  function openHref(session, href, now) {
    const current = session && Array.isArray(session.tabs) ? session : emptySession();
    const parsed = parseHref(href);
    const legacyId = premiumJobId(parsed.path);
    if (legacyId) {
      parsed.path = "/media-agent";
      parsed.search = "?work=" + encodeURIComponent(legacyId);
      parsed.hash = "";
    }
    if (!isShellPath(parsed.path)) {
      return { session: current, action: "ignore", target: null };
    }
    const existing = current.tabs.find(function (tab) {
      return tab.path === parsed.path;
    });
    let tabs = current.tabs.slice();
    let action = "show";
    if (!existing) {
      action = "load";
      tabs.push(tabRecord(parsed.path, parsed.hash, now));
      tabs = evict(tabs, parsed.path);
    } else if (parsed.search) {
      action = "load";
      tabs = touch(tabs, parsed.path, parsed.hash, now);
    } else if (parsed.path === "/settings" && parsed.hash && parsed.hash !== (existing.hash || "")) {
      action = "hash";
      tabs = touch(tabs, parsed.path, parsed.hash, now);
    } else {
      action = "show";
      tabs = touch(tabs, parsed.path, existing.hash || "", now);
    }
    const keptHash = action === "show" ? ((existing && existing.hash) || "") : parsed.hash;
    return {
      session: { active: parsed.path, tabs: tabs },
      action: action,
      target: {
        path: parsed.path,
        search: parsed.search,
        hash: keptHash,
        label: labelFor(parsed.path),
      },
    };
  }

  function closeTab(session, path) {
    const current = session && Array.isArray(session.tabs) ? session : emptySession();
    const normalized = normalizePath(path);
    if (current.tabs.length <= 1) return { ok: false, session: current };
    const index = current.tabs.findIndex(function (tab) {
      return tab.path === normalized;
    });
    if (index < 0) return { ok: false, session: current };
    const tabs = current.tabs.filter(function (tab) {
      return tab.path !== normalized;
    });
    let active = current.active;
    if (active === normalized) {
      const next = current.tabs[index + 1] || current.tabs[index - 1];
      active = next.path;
    }
    return { ok: true, session: { active: active, tabs: tabs } };
  }

  function restoreSession(jsonText) {
    try {
      const data = JSON.parse(jsonText);
      const tabs = [];
      (Array.isArray(data && data.tabs) ? data.tabs : []).forEach(function (row) {
        let path = normalizePath(row && row.path);
        if (premiumJobId(path)) path = "/media-agent";
        if (!isShellPath(path)) return;
        if (tabs.some(function (tab) { return tab.path === path; })) return;
        tabs.push(tabRecord(path, row.hash || "", row.activatedAt));
      });
      if (!tabs.length) return emptySession();
      let active = normalizePath(data.active);
      if (premiumJobId(active)) active = "/media-agent";
      if (!tabs.some(function (tab) { return tab.path === active; })) {
        active = tabs[tabs.length - 1].path;
      }
      return { active: active, tabs: tabs };
    } catch (err) {
      return emptySession();
    }
  }

  function frameSrc(path, search, hash) {
    const params = new URLSearchParams(search ? String(search).replace(/^\?/, "") : "");
    params.set("embed", "1");
    const query = params.toString();
    const suffix = hash ? (String(hash).charAt(0) === "#" ? hash : "#" + hash) : "";
    return normalizePath(path) + (query ? "?" + query : "") + suffix;
  }

  return {
    MAX_TABS: MAX_TABS,
    STORAGE_KEY: STORAGE_KEY,
    normalizePath: normalizePath,
    isShellPath: isShellPath,
    labelFor: labelFor,
    parseHref: parseHref,
    parseOpenParam: parseOpenParam,
    emptySession: emptySession,
    restoreSession: restoreSession,
    openHref: openHref,
    closeTab: closeTab,
    frameSrc: frameSrc,
  };
});
