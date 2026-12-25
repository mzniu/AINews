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
assert(s.isShellPath("/channel-radar") === true, "channel radar is a shell path");
assert(s.labelFor("/channel-radar") === "视频号雷达", "channel radar tab label");
assert(s.isShellPath("/knowledge-graph") === true, "knowledge graph is a shell path");
assert(s.isShellPath("/media-agent") === true, "media agent is a shell path");
assert(s.labelFor("/media-agent") === "自媒体 Agent", "media agent label");
assert(s.labelFor("/knowledge-graph") === "知识图谱", "knowledge graph label");
assert(s.isShellPath("/onboarding.html") === false, "onboarding excluded");
assert(s.isShellPath("/api/health") === false, "api excluded");
assert(s.isShellPath("/premium-video/f9e8abedca1644be8cf1847037ccd219") === true, "old premium url stays in the shell");
assert(s.labelFor("/premium-video/f9e8abedca1644be8cf1847037ccd219") === "自媒体 Agent", "old premium url uses the agent label");
assert(s.isShellPath("/premium-video") === false, "premium index is not a tab");
assert(s.isShellPath("/premium-video/../settings") === false, "premium path cannot escape");
const library = s.openHref(s.emptySession(), "/ingestion-library", 1).session;
const channelRadar = s.openHref(s.emptySession(), "/channel-radar", 1);
assert(channelRadar.action === "load", "channel radar opens in a new shell tab");
assert(channelRadar.target.path === "/channel-radar", "channel radar target is preserved");
assert(s.frameSrc(channelRadar.target.path, channelRadar.target.search, channelRadar.target.hash) === "/channel-radar?embed=1", "channel radar loads as an embedded page");
const premium = s.openHref(library, "/premium-video/f9e8abedca1644be8cf1847037ccd219", 2);
assert(premium.action === "load", "old premium url opens the agent");
assert(premium.target.path === "/media-agent", "tab path is the agent");
assert(premium.target.search === "?work=f9e8abedca1644be8cf1847037ccd219", "work id is kept");
assert(premium.target.label === "自媒体 Agent", "tab label");
const legacyRestored = s.restoreSession(JSON.stringify({
  active: "/premium-video/f9e8abedca1644be8cf1847037ccd219",
  tabs: [{ path: "/premium-video/f9e8abedca1644be8cf1847037ccd219", hash: "", activatedAt: 1 }],
}));
assert(legacyRestored.tabs.length === 1 && legacyRestored.tabs[0].path === "/media-agent", "stored premium tab becomes the agent");
assert(legacyRestored.active === "/media-agent", "active path rewritten");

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
const paths = ["/", "/ingestion-library", "/hot-radar", "/scrape", "/video-maker", "/pattern-lab", "/viral-ref", "/digital-human"];
for (let i = 0; i < 8; i += 1) {
  session = s.openHref(session, "/media-jobs?n=" + i, 100 + i).session;
  session = s.openHref(session, paths[i], 200 + i).session;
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
