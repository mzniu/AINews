(function () {
    function ainewsTauriHost() {
        try {
            if (window.top && window.top.__TAURI__) return window.top;
        } catch (err) { /* cross-origin top */ }
        return window;
    }

    const invoke = (cmd, args) => {
        const tauri = ainewsTauriHost().__TAURI__;
        if (!tauri?.core?.invoke) return Promise.reject(new Error('请在 AINews 桌面客户端中打开'));
        return tauri.core.invoke(cmd, args);
    };

    const panelState = {
        canAutoInstall: false,
        pendingManifest: null,
    };

    let updateProgressUnlisten = null;

    function setStatus(msg, isError) {
        const bar = document.getElementById('appUpdateStatusBar');
        if (!bar) return;
        bar.textContent = msg || '';
        bar.style.color = isError ? '#f87171' : '';
    }

    function setUpdateProgress(percent, label) {
        const wrap = document.getElementById('appUpdateProgress');
        const fill = document.getElementById('appUpdateProgressBar');
        const step = document.getElementById('appUpdateProgressLabel');
        if (!wrap || !fill) return;
        wrap.hidden = false;
        const pct = Math.min(100, Math.max(0, Number(percent) || 0));
        fill.style.width = `${pct}%`;
        wrap.querySelector('[role="progressbar"]')?.setAttribute('aria-valuenow', String(pct));
        if (step && label) step.textContent = label;
        if (label) setStatus(label, false);
    }

    function hideUpdateProgress() {
        const wrap = document.getElementById('appUpdateProgress');
        const fill = document.getElementById('appUpdateProgressBar');
        if (wrap) wrap.hidden = true;
        if (fill) fill.style.width = '0%';
        const step = document.getElementById('appUpdateProgressLabel');
        if (step) step.textContent = '';
    }

    function ensureUpdateProgressListener() {
        if (updateProgressUnlisten) return;
        const listen = ainewsTauriHost().__TAURI__?.event?.listen;
        if (!listen) return;
        listen('ainews:update-progress', (event) => {
            const p = event.payload || {};
            if (p.label) setUpdateProgress(p.percent, p.label);
        }).then((fn) => {
            updateProgressUnlisten = fn;
        });
    }

    function renderNotes(manifest) {
        const pre = document.getElementById('appUpdateNotes');
        if (!pre) return;
        if (manifest?.notes) {
            pre.textContent = manifest.notes;
            pre.hidden = false;
        } else {
            pre.hidden = true;
        }
    }

    function syncInstallButton() {
        const installBtn = document.getElementById('appUpdateInstallBtn');
        if (!installBtn) return;
        const ready = panelState.canAutoInstall && Boolean(panelState.pendingManifest);
        installBtn.disabled = !ready;
        installBtn.title = ready
            ? '下载并安装已检查到的新版本'
            : '请先点击「检查更新」，在发现新版本后再安装';
    }

    async function runDownloadInstall() {
        ensureUpdateProgressListener();
        hideUpdateProgress();
        setUpdateProgress(5, '正在准备更新…');
        await invoke('update_download_install');
    }

    async function loadAppUpdatePanel() {
        const versionEl = document.getElementById('appUpdateVersion');
        const channelEl = document.getElementById('appUpdateChannel');
        const installHint = document.getElementById('appUpdateInstallHint');
        panelState.pendingManifest = null;
        hideUpdateProgress();
        setStatus('加载版本信息…');
        try {
            const info = await invoke('update_app_info');
            if (versionEl) versionEl.textContent = info.version || '—';
            if (channelEl) channelEl.textContent = info.updateChannel || 'stable';
            panelState.canAutoInstall = Boolean(info.canAutoInstall);
            if (installHint) {
                installHint.textContent = info.canAutoInstall
                    ? '当前为 NSIS 安装，支持一键更新。请先检查更新，确认有新版本后再安装。'
                    : '当前为便携目录，请从官网下载完整安装包升级。';
            }
            renderNotes(null);
            setStatus('');
        } catch (e) {
            setStatus(String(e), true);
        } finally {
            syncInstallButton();
        }
    }

    async function checkForUpdates() {
        const checkBtn = document.getElementById('appUpdateCheckBtn');
        if (checkBtn) checkBtn.disabled = true;
        panelState.pendingManifest = null;
        syncInstallButton();
        hideUpdateProgress();
        setStatus('正在检查更新…');
        try {
            const gate = await invoke('update_run_gate');
            if (gate.blocked) {
                setStatus(gate.message || '无法继续', true);
                renderNotes(gate.manifest);
                if (gate.state === 'forceUpdate' && gate.canAutoInstall && gate.manifest) {
                    panelState.pendingManifest = gate.manifest;
                    syncInstallButton();
                    if (window.confirm(`${gate.message}\n\n是否立即下载并安装？`)) {
                        await runDownloadInstall();
                    }
                }
                return;
            }
            if (gate.state === 'optionalUpdate' && gate.manifest) {
                panelState.pendingManifest = gate.manifest;
                setStatus(`发现新版本 ${gate.manifest.version}，可点击「安装最新版」。`);
                renderNotes(gate.manifest);
            } else {
                setStatus('已是最新版本');
                renderNotes(null);
            }
        } catch (e) {
            setStatus(String(e), true);
        } finally {
            syncInstallButton();
            if (checkBtn) checkBtn.disabled = false;
        }
    }

    async function installUpdate() {
        if (!panelState.pendingManifest) {
            setStatus('请先检查更新，确认有新版本后再安装。', true);
            return;
        }
        const btn = document.getElementById('appUpdateInstallBtn');
        if (btn) btn.disabled = true;
        try {
            await runDownloadInstall();
        } catch (e) {
            hideUpdateProgress();
            setStatus(String(e), true);
        } finally {
            syncInstallButton();
        }
    }

    window.loadAppUpdateSettings = loadAppUpdatePanel;

    document.getElementById('appUpdateCheckBtn')?.addEventListener('click', () => {
        checkForUpdates().catch(() => {});
    });
    document.getElementById('appUpdateInstallBtn')?.addEventListener('click', () => {
        installUpdate().catch(() => {});
    });

    ensureUpdateProgressListener();

    const tauri = ainewsTauriHost().__TAURI__;
    tauri?.event?.listen?.('update://gate', (event) => {
        const gate = event?.payload;
        if (!gate || gate.state !== 'optionalUpdate' || !gate.manifest) return;
        panelState.pendingManifest = gate.manifest;
        if (document.getElementById('panel-about')?.hidden === false) {
            setStatus(gate.message || '发现新版本');
            renderNotes(gate.manifest);
            syncInstallButton();
        }
    });
})();
