#!/usr/bin/env python3
"""Write publish_accounts.html and slim publish_center.html (UTF-8)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"

PUBLISH_ACCOUNTS_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AINews · 账号绑定</title>
    <link rel="stylesheet" href="/static/css/tokens.css">
    <link rel="stylesheet" href="/static/css/app_shell.css?v=20260917e">
    <link rel="stylesheet" href="/static/css/components/pipeline_bar.css?v=20260916">
    <script src="/static/js/shared/theme.js?v=20260917e"></script>
    <script src="/static/js/shared/desktop_window.js?v=20260911c" defer></script>
    <script src="/static/js/shared/app_nav.js?v=20260917e" defer></script>
    <script src="/static/js/shared/pipeline_stepper.js?v=20260916" defer></script>
    <script src="/static/js/publish_accounts.js?v=20260917" defer></script>
    <style>
        .accounts-shell { max-width: 1100px; margin: 0 auto; }
        .accounts-header { display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }
        .accounts-header h1 { margin: 0 0 6px; }
        .accounts-lead { margin: 0; color: var(--app-text-soft); font-size: 14px; }
        .accounts-flex { display: flex; flex-wrap: wrap; gap: 12px; align-items: stretch; }
        .account-card {
            flex: 1 1 220px;
            min-width: 220px;
            max-width: 300px;
            border: 1px solid var(--app-border);
            border-radius: var(--app-radius-lg);
            padding: 14px;
            background: var(--app-card-solid);
        }
        .account-platform { font-size: 12px; color: var(--app-muted); margin-top: 4px; }
        .account-actions { margin-top: 8px; display: flex; gap: 6px; flex-wrap: wrap; }
        .status-active { color: var(--color-success); }
        .status-expired { color: var(--color-error); }
        .status-unknown { color: var(--color-warning); }
        .status-checking { color: var(--app-muted); }
        .add-account-wrap { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
        #addPlatformSelect { width: auto; min-width: 180px; margin: 0; }
        .qr-modal { display: none; position: fixed; inset: 0; background: rgba(0,0,0,.45); z-index: 2000; align-items: center; justify-content: center; }
        .qr-box { padding: 24px; border-radius: 12px; text-align: center; max-width: 360px; background: var(--app-card-solid); }
        #qrImage { max-width: 280px; margin: 12px auto; display: block; }
    </style>
</head>
<body class="app-page">
    <div id="app-nav-root"></div>

    <div class="accounts-shell">
        <div id="pipeline-bar-root"></div>
        <header class="accounts-header">
            <div>
                <h1>账号绑定</h1>
                <p class="accounts-lead">各平台扫码登录与账号状态管理；绑定后可在发布队列与快速发布中使用。</p>
            </div>
            <div>
                <a class="btn btn-soft" href="/publish-center">发布设置</a>
            </div>
        </header>

        <div id="workerBanner" class="soft-banner soft-banner-warn" hidden>
            ⚠️ 发布 worker 未运行。若使用独立进程模式，请执行 <code>scripts/run_publish_worker.bat</code>；或于 <code>.env</code> 设置 <code>PUBLISH_WORKER_MODE=embedded</code>（默认）后仅启动 web_server。
        </div>

        <section class="soft-card">
            <h2 style="margin-top:0;">账号管理</h2>
            <div class="add-account-wrap">
                <select id="addPlatformSelect" class="form-control"></select>
                <button type="button" class="btn" id="addAccountBtn">+ 添加账号</button>
            </div>
            <div id="accountsGrid" style="margin-top:16px;"></div>
        </section>
    </div>

    <div id="qrModal" class="qr-modal">
        <div class="qr-box">
            <h3 id="qrModalTitle">扫码登录</h3>
            <p id="qrStatusText">等待扫码…</p>
            <img id="qrImage" alt="二维码" />
            <div style="margin-top:12px;">
                <button type="button" class="btn-secondary btn" id="qrCloseBtn">关闭</button>
            </div>
        </div>
    </div>
</body>
</html>
"""

# Slim settings page: rollout + auto-publish + first comment + quick publish only.
PUBLISH_CENTER_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AINews · 发布设置</title>
    <link rel="stylesheet" href="/static/css/tokens.css">
    <link rel="stylesheet" href="/static/css/app_shell.css?v=20260917">
    <link rel="stylesheet" href="/static/css/components/pipeline_bar.css?v=20260916">
    <script src="/static/js/shared/theme.js?v=20260917"></script>
    <script src="/static/js/shared/ui.js?v=20260916"></script>
    <script src="/static/js/shared/datetime.js?v=20260813f"></script>
    <script src="/static/js/shared/desktop_window.js?v=20260911c" defer></script>
    <script src="/static/js/shared/app_nav.js?v=20260917a" defer></script>
    <script src="/static/js/shared/pipeline_stepper.js?v=20260916" defer></script>
    <style>
        .container { max-width: 1100px; margin: 0 auto; }
        .auto-publish-toggle { display: flex; align-items: center; gap: 10px; font-size: 15px; cursor: pointer; user-select: none; }
        .auto-publish-toggle input { width: 18px; height: 18px; cursor: pointer; }
        .auto-publish-grade { margin-top: 14px; max-width: 420px; }
        .auto-publish-grade label { display: block; font-size: 14px; margin-bottom: 4px; }
        .auto-publish-grade select, .auto-publish-grade input[type="number"], .auto-publish-grade input[type="time"] { width: 100%; margin: 0; }
        .auto-publish-spacing { margin-top: 14px; max-width: 420px; display: grid; gap: 12px; }
        .quiet-hours-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
        .quiet-hours-row input[type="time"] { width: auto; min-width: 120px; }
    </style>
</head>
<body class="app-page">
    <div id="app-nav-root"></div>

    <div class="container">
        <div id="pipeline-bar-root"></div>
        <h1>发布设置</h1>
        <p class="hint">自动发布、首评与策略灰度；账号与队列请从左侧「发布中心」进入独立页面。</p>

        <div id="workerBanner" class="soft-banner soft-banner-warn" hidden>
            ⚠️ 发布 worker 未运行。若使用独立进程模式，请执行 <code>scripts/run_publish_worker.bat</code>；或于 <code>.env</code> 设置 <code>PUBLISH_WORKER_MODE=embedded</code>（默认）后仅启动 web_server。
        </div>

        <div id="rolloutStatusPanel" class="soft-card">
            <div style="display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap;">
                <h2 style="margin:0;font-size:16px;">发布策略灰度</h2>
                <div style="display:flex;gap:8px;flex-wrap:wrap;">
                    <a class="btn btn-soft" href="/candidate-pool">候选池</a>
                    <button type="button" class="btn-secondary btn" id="rolloutRefreshBtn">刷新策略状态</button>
                </div>
            </div>
            <p class="hint" style="margin:8px 0 0;">展示候选策略版本、平台预算使用率、成熟 D1 指标与队列天数。当前为 shadow 阶段时不会按新策略派发。</p>
            <div id="rolloutStatusBody" class="small text-muted" style="margin-top:10px;line-height:1.6;">加载中…</div>
        </div>

        <div class="soft-card">
            <h2>自动发布</h2>
            <label class="auto-publish-toggle">
                <input type="checkbox" id="autoPublishEnabled">
                <span>出片成功后自动为所有已登录平台创建发布任务</span>
            </label>
            <div class="auto-publish-grade">
                <label for="autoPublishMinGrade">最低评分等级</label>
                <select id="autoPublishMinGrade" class="form-control">
                    <option value="S">S 级及以上（仅 S）</option>
                    <option value="A">A 级及以上（S、A）</option>
                    <option value="B">B 级及以上（S、A、B）</option>
                    <option value="C">C 级及以上（S、A、B、C）</option>
                </select>
            </div>
            <div class="auto-publish-spacing">
                <div>
                    <label for="autoPublishInterval">发布间隔（分钟，按文章）</label>
                    <input type="number" id="autoPublishInterval" class="form-control" min="15" max="240" step="15" value="60">
                </div>
                <label class="auto-publish-toggle">
                    <input type="checkbox" id="quietHoursEnabled">
                    <span>启用禁发时段（北京时间，仅自动发布）</span>
                </label>
                <div class="quiet-hours-row">
                    <label for="quietHoursStart">开始</label>
                    <input type="time" id="quietHoursStart" value="23:00">
                    <label for="quietHoursEnd">结束</label>
                    <input type="time" id="quietHoursEnd" value="07:00">
                </div>
            </div>
            <p id="autoPublishHint" class="hint" style="margin-top:8px;">
                关闭开关后仍会出片，但不会自动入发布队列。等级门槛仅对自动发布生效。间隔按<strong>文章</strong>计算，同篇各平台共用档期；改间隔仅影响之后新入队的任务。禁发时段内自动任务会顺延，手动发布不受限。</p>
        </div>

        <div class="soft-card">
            <h2>发布后首评</h2>
            <label class="auto-publish-toggle">
                <input type="checkbox" id="firstCommentEnabled">
                <span>发布成功后自动发首评（作者账号，支持抖音/快手/视频号/小红书）</span>
            </label>
            <p class="hint" style="margin-top:8px;">
                首评文案在出片时由 AI 生成并随任务快照；发评失败不影响「已发布」状态。抖音为同会话发评，其他平台在发布完成后独立会话发评；作品入库可能有延迟，系统会等待后再发评。</p>
        </div>

        <div class="soft-card">
            <h2>快速发布</h2>
            <label>选择视频</label>
            <div class="quick-video-row" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:8px;">
                <button type="button" class="btn btn-secondary" id="quickPickVideoBtn">选择本地视频…</button>
                <input type="file" id="quickVideoFile" accept="video/mp4,video/webm,video/quicktime,video/x-matroska,.mp4,.mov,.webm,.mkv" hidden />
                <span id="quickVideoLabel" class="hint">未选择文件</span>
            </div>
            <input type="hidden" id="quickVideo" value="" />
            <label class="hint">或从本机已生成视频</label>
            <select id="quickVideoLibrary" class="form-control">
                <option value="">— 可选 —</option>
            </select>
            <label>标题</label>
            <input id="quickTitle" class="form-control" />
            <label>描述</label>
            <textarea id="quickDescription" class="form-control" rows="2"></textarea>
            <label>标签（逗号分隔）</label>
            <input id="quickTags" class="form-control" />
            <label>首评（可选）</label>
            <textarea id="quickFirstComment" class="form-control" rows="2" maxlength="50" placeholder="15~50字，问句优先"></textarea>
            <label>发布账号</label>
            <select id="quickAccount" class="form-control"></select>
            <button type="button" class="btn" id="quickPublishBtn" style="margin-top:8px;">确认发布</button>
        </div>
    </div>

    <script>
        let platformCatalog = [];

        function quietTimeToInput(value) {
            const text = String(value || '').trim();
            if (!text) return '23:00';
            const match = text.match(/^(\\d{1,2}):(\\d{2})$/);
            if (!match) return text;
            return `${match[1].padStart(2, '0')}:${match[2]}`;
        }

        async function checkHealth() {
            const banner = document.getElementById('workerBanner');
            if (!banner) return;
            try {
                const resp = await fetch('/api/publishing/health');
                if (!resp.ok) return;
                const data = await resp.json();
                banner.hidden = !!data.worker_reachable;
                if (!data.worker_reachable && data.worker_mode === 'embedded') {
                    banner.textContent = '⚠️ 内嵌发布 worker 未就绪，请重启 web_server 或查看日志。';
                }
            } catch (_err) {
            }
        }

        function formatRolloutNumber(value, digits = 0) {
            if (value === null || value === undefined || value === '') return '—';
            const n = Number(value);
            if (!Number.isFinite(n)) return '—';
            return digits ? n.toFixed(digits) : String(Math.round(n));
        }

        async function loadRolloutStatus() {
            const body = document.getElementById('rolloutStatusBody');
            if (!body) return;
            try {
                const resp = await fetch('/api/publishing/rollout/status');
                const data = await resp.json();
                if (!data.success) {
                    body.textContent = '策略状态加载失败';
                    return;
                }
                const queueDays = formatRolloutNumber(data.queue?.oldest_age_days, 1);
                const lines = [
                    `policy_version=${data.policy_version || '—'} · enabled=${data.enabled ? '是' : '否'} · shadow=${data.shadow_mode ? '是' : '否'} · 队列约 ${queueDays} 天（${data.queue?.job_count || 0} 条）`,
                ];
                const platforms = data.platforms || {};
                Object.keys(platforms).forEach((platform) => {
                    const row = platforms[platform] || {};
                    const mature = row.mature?.['24h'] || {};
                    const budget = row.budget || {};
                    const candidates = row.candidates || {};
                    const gate = row.stage_gate || {};
                    lines.push(
                        `${platform}: ${row.mode || '—'} · 预算 ${budget.used || 0}/${budget.daily_limit || '—'} · 候选 pending=${candidates.pending || 0}/deferred=${candidates.deferred || 0} · D1中位=${formatRolloutNumber(mature.median_views)} 完播=${formatRolloutNumber((mature.completion_rate || 0) * (mature.completion_rate <= 1 ? 100 : 1), 1)}% · 晋级=${gate.passed ? '可' : '否'}${row.kill_switch?.active ? ' · 已止损' : ''}`
                    );
                });
                body.innerHTML = lines.map((line) => `<div>${line}</div>`).join('');
            } catch (err) {
                body.textContent = '策略状态加载失败';
            }
        }

        document.getElementById('rolloutRefreshBtn')?.addEventListener('click', loadRolloutStatus);

        function platformName(platformId) {
            const p = platformCatalog.find(x => x.id === platformId);
            return (p && p.display_name) || platformId;
        }

        async function loadPlatformCatalog() {
            const resp = await fetch('/api/publishing/platforms');
            const data = await resp.json();
            platformCatalog = data.platforms || [];
        }

        async function loadFirstCommentSettings() {
            const resp = await fetch('/api/publishing/first-comment/settings');
            const data = await resp.json();
            const checkbox = document.getElementById('firstCommentEnabled');
            if (checkbox) checkbox.checked = !!data.enabled;
        }

        async function saveFirstCommentSettings(payload) {
            const resp = await fetch('/api/publishing/first-comment/settings', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || data.message || '保存失败');
            return data;
        }

        async function loadAutoPublishSettings() {
            const resp = await fetch('/api/publishing/auto-publish/settings');
            const data = await resp.json();
            const checkbox = document.getElementById('autoPublishEnabled');
            if (checkbox) checkbox.checked = !!data.enabled;
            const gradeSelect = document.getElementById('autoPublishMinGrade');
            if (gradeSelect && data.min_grade) {
                gradeSelect.value = data.min_grade;
                gradeSelect.dataset.lastValue = data.min_grade;
            }
            const intervalInput = document.getElementById('autoPublishInterval');
            if (intervalInput) {
                intervalInput.value = data.interval_minutes ?? 60;
                intervalInput.dataset.lastValue = String(intervalInput.value);
            }
            const quietEnabled = document.getElementById('quietHoursEnabled');
            if (quietEnabled) {
                quietEnabled.checked = !!data.quiet_hours_enabled;
                quietEnabled.dataset.lastValue = quietEnabled.checked ? '1' : '0';
            }
            const quietStart = document.getElementById('quietHoursStart');
            const quietEnd = document.getElementById('quietHoursEnd');
            if (quietStart) {
                quietStart.value = quietTimeToInput(data.quiet_hours_start || '23:00');
                quietStart.dataset.lastValue = quietStart.value;
            }
            if (quietEnd) {
                quietEnd.value = quietTimeToInput(data.quiet_hours_end || '07:00');
                quietEnd.dataset.lastValue = quietEnd.value;
            }
        }

        async function saveAutoPublishSettings(payload) {
            const resp = await fetch('/api/publishing/auto-publish/settings', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || data.message || '保存失败');
            return data;
        }

        async function loadAccountsForQuickPublish() {
            const resp = await fetch('/api/publishing/accounts');
            const data = await resp.json();
            const accounts = data.accounts || [];
            const publishable = accounts.filter(a => a.status === 'active' && a.can_publish);
            const quick = document.getElementById('quickAccount');
            if (!quick) return;
            quick.innerHTML = publishable.length
                ? publishable.map(a => `<option value="${a.id}">${a.nickname} (${a.platform_display_name || platformName(a.platform)})</option>`).join('')
                : '<option value="">暂无可发布账号</option>';
        }

        function setQuickVideoPath(path, label) {
            const hidden = document.getElementById('quickVideo');
            const hint = document.getElementById('quickVideoLabel');
            const library = document.getElementById('quickVideoLibrary');
            if (hidden) hidden.value = path || '';
            if (hint) hint.textContent = label || path || '未选择文件';
            if (library && path) library.value = '';
        }

        async function loadVideos() {
            const resp = await fetch('/api/list-videos');
            const data = await resp.json();
            const sel = document.getElementById('quickVideoLibrary');
            if (!sel) return;
            const videos = data.videos || [];
            const options = videos.map((v) => {
                const path = v.local_path || v.path || (v.filename ? `/data/videos/${v.filename}` : '');
                const label = v.filename || path.split('/').pop() || path;
                if (!path) return '';
                const value = path.startsWith('/') ? path : `/${path}`;
                return `<option value="${value}">${label}</option>`;
            }).filter(Boolean);
            sel.innerHTML = options.length
                ? `<option value="">— 可选 —</option>${options.join('')}`
                : '<option value="">暂无已生成视频</option>';
        }

        document.getElementById('quickPickVideoBtn')?.addEventListener('click', () => {
            document.getElementById('quickVideoFile')?.click();
        });

        document.getElementById('quickVideoFile')?.addEventListener('change', async (event) => {
            const file = event.target.files?.[0];
            if (!file) return;
            if (file.size > 200 * 1024 * 1024) {
                alert('视频不能超过 200MB');
                event.target.value = '';
                return;
            }
            const label = document.getElementById('quickVideoLabel');
            if (label) label.textContent = `上传中：${file.name}…`;
            const formData = new FormData();
            formData.append('video', file);
            try {
                const resp = await fetch('/upload-local-video', { method: 'POST', body: formData });
                const result = await resp.json();
                if (!resp.ok || !result.success) {
                    throw new Error(result.detail || result.message || '上传失败');
                }
                const videoPath = result.video_path || result.image_path;
                setQuickVideoPath(videoPath, file.name);
            } catch (err) {
                alert('视频上传失败: ' + (err.message || err));
                setQuickVideoPath('', '未选择文件');
            } finally {
                event.target.value = '';
            }
        });

        document.getElementById('quickVideoLibrary')?.addEventListener('change', (event) => {
            const path = event.target.value;
            if (!path) return;
            setQuickVideoPath(path, path.split('/').pop() || path);
        });

        document.getElementById('quickPublishBtn')?.addEventListener('click', async () => {
            const videoPath = document.getElementById('quickVideo')?.value?.trim();
            if (!videoPath) {
                alert('请先选择本地视频，或从已生成视频中选择');
                return;
            }
            const body = {
                account_id: document.getElementById('quickAccount').value,
                video_path: videoPath,
                title: document.getElementById('quickTitle').value.trim(),
                description: document.getElementById('quickDescription').value.trim(),
                tags: document.getElementById('quickTags').value.split(/[,，]/).map(s => s.trim()).filter(Boolean),
                source_type: 'manual',
            };
            const firstComment = document.getElementById('quickFirstComment').value.trim();
            if (firstComment) body.first_comment_text = firstComment;
            const resp = await fetch('/api/publishing/jobs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
            if (resp.ok) {
                alert('已提交，可在「发布队列」查看进度');
            } else {
                const e = await resp.json();
                alert('失败: ' + JSON.stringify(e.detail));
            }
        });

        document.getElementById('firstCommentEnabled')?.addEventListener('change', async (event) => {
            const enabled = event.target.checked;
            try {
                await saveFirstCommentSettings({ enabled });
            } catch (err) {
                event.target.checked = !enabled;
                alert('保存首评开关失败: ' + err.message);
            }
        });

        document.getElementById('autoPublishEnabled')?.addEventListener('change', async (event) => {
            const enabled = event.target.checked;
            try {
                await saveAutoPublishSettings({ enabled });
            } catch (err) {
                event.target.checked = !enabled;
                alert('保存自动发布开关失败: ' + err.message);
            }
        });

        document.getElementById('autoPublishMinGrade')?.addEventListener('change', async (event) => {
            const minGrade = event.target.value;
            const previous = event.target.dataset.lastValue || 'S';
            try {
                await saveAutoPublishSettings({ min_grade: minGrade });
                event.target.dataset.lastValue = minGrade;
            } catch (err) {
                event.target.value = previous;
                alert('保存自动发布等级失败: ' + err.message);
            }
        });

        document.getElementById('autoPublishInterval')?.addEventListener('change', async (event) => {
            const value = Number(event.target.value);
            const previous = Number(event.target.dataset.lastValue || '60');
            if (!Number.isFinite(value) || value < 15 || value > 240) {
                event.target.value = previous;
                alert('间隔须在 15–240 分钟之间');
                return;
            }
            try {
                await saveAutoPublishSettings({ interval_minutes: value });
                event.target.dataset.lastValue = String(value);
                alert('间隔已保存，仅影响之后新入队的任务');
            } catch (err) {
                event.target.value = previous;
                alert('保存发布间隔失败: ' + err.message);
            }
        });

        async function saveQuietHours() {
            const enabled = document.getElementById('quietHoursEnabled').checked;
            const start = document.getElementById('quietHoursStart').value;
            const end = document.getElementById('quietHoursEnd').value;
            await saveAutoPublishSettings({
                quiet_hours_enabled: enabled,
                quiet_hours_start: start,
                quiet_hours_end: end,
            });
            document.getElementById('quietHoursEnabled').dataset.lastValue = enabled ? '1' : '0';
            document.getElementById('quietHoursStart').dataset.lastValue = start;
            document.getElementById('quietHoursEnd').dataset.lastValue = end;
        }

        document.getElementById('quietHoursEnabled')?.addEventListener('change', async (event) => {
            const enabled = event.target.checked;
            const previous = event.target.dataset.lastValue === '1';
            try {
                await saveQuietHours();
            } catch (err) {
                event.target.checked = previous;
                alert('保存禁发时段失败: ' + err.message);
            }
        });

        document.getElementById('quietHoursStart')?.addEventListener('change', async (event) => {
            const previous = event.target.dataset.lastValue || '23:00';
            try {
                await saveQuietHours();
            } catch (err) {
                event.target.value = previous;
                alert('保存禁发开始时间失败: ' + err.message);
            }
        });

        document.getElementById('quietHoursEnd')?.addEventListener('change', async (event) => {
            const previous = event.target.dataset.lastValue || '07:00';
            try {
                await saveQuietHours();
            } catch (err) {
                event.target.value = previous;
                alert('保存禁发结束时间失败: ' + err.message);
            }
        });

        async function init() {
            checkHealth();
            await loadPlatformCatalog();
            loadAutoPublishSettings();
            loadFirstCommentSettings();
            loadAccountsForQuickPublish();
            loadVideos();
            loadRolloutStatus();
            setInterval(checkHealth, 15000);
        }

        init();
    </script>
</body>
</html>
"""


def main() -> None:
    (STATIC / "publish_accounts.html").write_text(PUBLISH_ACCOUNTS_HTML, encoding="utf-8", newline="\n")
    (STATIC / "publish_center.html").write_text(PUBLISH_CENTER_HTML, encoding="utf-8", newline="\n")
    print("Wrote publish_accounts.html and publish_center.html")


if __name__ == "__main__":
    main()
