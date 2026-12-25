/**
 * 固定外壳：最近打开的业务页放在隐藏 iframe 里，切换时不重新加载。
 */
(function () {
    const api = window.AinewsTabSession;
    if (!api || api.normalizePath(location.pathname) !== "/app") return;

    const bar = document.getElementById("app-tab-bar");
    const frames = document.getElementById("app-tab-frames");
    if (!bar || !frames) return;

    let session = api.emptySession();

    function frameEl(path) {
        return frames.querySelector('iframe[data-path="' + CSS.escape(path) + '"]');
    }

    function persist() {
        localStorage.setItem(api.STORAGE_KEY, JSON.stringify(session));
        if (window.AppNav && typeof window.AppNav.setActivePath === "function") {
            window.AppNav.setActivePath(session.active);
        }
    }

    function onFrameLoad(frame) {
        let loc;
        try {
            loc = frame.contentWindow.location;
        } catch (err) {
            return;
        }
        if (!loc || !loc.pathname || loc.href === "about:blank") return;
        notifyFrameActive(frame, frame.dataset.active === "1");
        const path = api.normalizePath(loc.pathname);
        if (!api.isShellPath(path)) {
            frame.dataset.stale = "1";
            return;
        }
        if (path === frame.dataset.path) {
            delete frame.dataset.stale;
            return;
        }
        const href = loc.pathname + loc.search + loc.hash;
        const result = api.openHref(session, href, Date.now());
        if (!result || result.action === "ignore") return;
        session = result.session;
        const other = frameEl(path);
        if (other && other !== frame) other.remove();
        frame.dataset.path = path;
        frame.title = api.labelFor(path);
        delete frame.dataset.stale;
        persist();
        render();
        showOnly(session.active);
    }

    function notifyFrameActive(frame, active) {
        if (!frame.contentWindow || !frame.getAttribute("src")) return;
        frame.contentWindow.postMessage(
            { type: "ainews-tab-visibility", active: Boolean(active) },
            location.origin
        );
    }

    function ensureFrame(path) {
        let frame = frameEl(path);
        if (frame) return frame;
        frame = document.createElement("iframe");
        frame.dataset.path = path;
        frame.dataset.active = "0";
        frame.setAttribute("inert", "");
        frame.title = api.labelFor(path);
        frame.addEventListener("load", function () {
            onFrameLoad(frame);
        });
        frames.appendChild(frame);
        return frame;
    }

    function showOnly(path) {
        frames.querySelectorAll("iframe").forEach(function (frame) {
            const on = frame.dataset.path === path;
            frame.dataset.active = on ? "1" : "0";
            if (on) frame.removeAttribute("inert");
            else frame.setAttribute("inert", "");
            notifyFrameActive(frame, on);
            if (on && frame.dataset.stale === "1") {
                const tab = session.tabs.find(function (item) {
                    return item.path === path;
                });
                frame.src = api.frameSrc(path, "", tab ? tab.hash : "");
                delete frame.dataset.stale;
            }
        });
    }

    function applyResult(result) {
        if (!result || result.action === "ignore" || !result.target) return;
        session = result.session;
        const target = result.target;
        if (result.action === "load") {
            const frame = ensureFrame(target.path);
            frame.src = api.frameSrc(target.path, target.search, target.hash);
        } else if (result.action === "hash") {
            const frame = frameEl(target.path);
            if (frame && frame.contentWindow && frame.getAttribute("src")) {
                frame.contentWindow.location.hash = target.hash || "";
            } else {
                const created = ensureFrame(target.path);
                created.src = api.frameSrc(target.path, "", target.hash);
            }
        } else {
            const frame = ensureFrame(target.path);
            if (!frame.getAttribute("src")) {
                frame.src = api.frameSrc(target.path, target.search, target.hash);
            }
        }
        persist();
        render();
        showOnly(session.active);
    }

    function render() {
        bar.textContent = "";
        session.tabs.forEach(function (tab) {
            const wrap = document.createElement("div");
            wrap.className = "app-tab" + (tab.path === session.active ? " is-active" : "");
            const button = document.createElement("button");
            button.type = "button";
            button.className = "app-tab-main";
            button.setAttribute("role", "tab");
            button.setAttribute("aria-selected", tab.path === session.active ? "true" : "false");
            button.textContent = tab.label;
            button.addEventListener("click", function () {
                applyResult(api.openHref(session, tab.path + (tab.hash || ""), Date.now()));
            });
            wrap.appendChild(button);
            if (session.tabs.length > 1) {
                const close = document.createElement("button");
                close.type = "button";
                close.className = "app-tab-close";
                close.setAttribute("aria-label", "关闭 " + tab.label);
                close.textContent = "×";
                close.addEventListener("click", function (event) {
                    event.stopPropagation();
                    const closed = api.closeTab(session, tab.path);
                    if (!closed.ok) return;
                    const node = frameEl(tab.path);
                    if (node) node.remove();
                    session = closed.session;
                    const active = session.tabs.find(function (item) {
                        return item.path === session.active;
                    });
                    if (active && !frameEl(active.path)) {
                        applyResult(api.openHref(session, active.path + (active.hash || ""), Date.now()));
                        return;
                    }
                    persist();
                    render();
                    showOnly(session.active);
                });
                wrap.appendChild(close);
            }
            bar.appendChild(wrap);
        });
        var activeTab = bar.querySelector(".app-tab.is-active");
        if (activeTab && activeTab.scrollIntoView) {
            activeTab.scrollIntoView({ inline: "nearest", block: "nearest" });
        }
    }

    function open(href) {
        applyResult(api.openHref(session, href, Date.now()));
    }

    async function refreshActive() {
        if ("caches" in window) {
            const keys = await caches.keys();
            await Promise.all(keys.map(function (key) {
                return caches.delete(key);
            }));
        }
        const frame = frames.querySelector('iframe[data-active="1"]');
        if (!frame || !frame.getAttribute("src")) return;
        const url = new URL(frame.src, location.href);
        url.searchParams.set("_refresh", String(Date.now()));
        frame.src = url.pathname + url.search + url.hash;
    }

    window.addEventListener("message", function (event) {
        if (event.origin !== location.origin) return;
        if (!event.data) return;

        if (event.data.type === "ainews-pick-local-video") {
            const owned = Array.prototype.some.call(frames.querySelectorAll("iframe"), function (frame) {
                return frame.contentWindow === event.source;
            });
            if (!owned) return;
            const requestId = event.data.requestId;
            const reply = function (payload) {
                if (!event.source || typeof event.source.postMessage !== "function") return;
                event.source.postMessage(Object.assign({ type: "ainews-pick-local-video-result", requestId: requestId }, payload), location.origin);
            };
            const invoke = window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke;
            if (!invoke) {
                reply({ error: "no_tauri" });
                return;
            }
            invoke("pick_local_video_for_publish")
                .then(function (path) {
                    reply({ path: path || null });
                })
                .catch(function (err) {
                    reply({ error: String(err && err.message ? err.message : err) });
                });
            return;
        }

        if (event.data.type !== "ainews-open") return;
        const owned = Array.prototype.some.call(frames.querySelectorAll("iframe"), function (frame) {
            return frame.contentWindow === event.source;
        });
        if (!owned) return;
        open(String(event.data.href || ""));
    });

    function boot() {
        let stored = api.emptySession();
        try {
            stored = api.restoreSession(localStorage.getItem(api.STORAGE_KEY));
        } catch (err) {
            stored = api.emptySession();
        }
        const requested = api.parseOpenParam(new URLSearchParams(location.search).get("open"));
        if (requested && api.isShellPath(requested.path)) {
            session = stored.tabs.length ? stored : api.emptySession();
            applyResult(api.openHref(session, requested.path + requested.search + requested.hash, Date.now()));
        } else if (stored.tabs.length) {
            const active = stored.tabs.find(function (tab) {
                return tab.path === stored.active;
            }) || stored.tabs[stored.tabs.length - 1];
            session = stored;
            session.active = active.path;
            applyResult(api.openHref(session, active.path + (active.hash || ""), Date.now()));
        } else {
            applyResult(api.openHref(api.emptySession(), "/", Date.now()));
        }
        const clean = new URL(location.href);
        clean.searchParams.delete("open");
        history.replaceState(null, "", clean.pathname + (clean.search || "") + (clean.hash || ""));
    }

    window.AppShell = {
        open: open,
        refreshActive: refreshActive,
        activePath: function () {
            return session.active;
        },
    };

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", boot);
    } else {
        boot();
    }
})();
