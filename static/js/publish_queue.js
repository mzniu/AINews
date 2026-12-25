(function () {
    const ACTIVE_STATUSES = new Set(['pending', 'uploading']);
    const PUBLISH_RETRY_MAX = 3;
    const STATUS_LABEL = {
        pending: '等待中',
        uploading: '上传中',
        failed: '失败',
    };

    let scheduleJobId = null;
    let scheduleIsArticleGroup = false;
    let platformsJobId = null;
    let platformsIsArticleGroup = false;
    let platformsSingleOnly = false;
    let platformCatalog = [];
    let accountCatalog = [];
    let refreshTimer = null;
    let shellTabActive = window.parent === window;
    let initialized = false;
    let initialLoadStarted = false;
    let initialLoadPending = false;
    let refreshAfterInitialLoad = false;

    function esc(text) {
        return String(text ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/"/g, '&quot;');
    }

    function parseJobTime(value) {
        if (!value) return null;
        const parsed = parseServerDateTime(value);
        return parsed ? parsed.getTime() : null;
    }

    function statusLabel(status) {
        return STATUS_LABEL[status] || status;
    }

    function statusClass(status) {
        return status === 'uploading' ? 'status-uploading' : 'status-pending';
    }

    function formatSchedule(job) {
        if (job.status !== 'pending') return '—';
        return job.scheduled_at ? formatBeijingDateTime(job.scheduled_at) : '尽快';
    }

    function groupQueueJobs(jobs) {
        const active = jobs.filter((job) => ACTIVE_STATUSES.has(job.status));
        const singles = [];
        const articleGroups = new Map();

        active.forEach((job) => {
            if (job.source_type === 'ingestion' && job.source_id) {
                const key = job.source_id;
                if (!articleGroups.has(key)) {
                    articleGroups.set(key, {
                        type: 'article',
                        sourceId: key,
                        title: job.title,
                        scheduledAt: job.scheduled_at,
                        createdAt: job.created_at,
                        representativeJobId: job.id,
                        jobs: [],
                    });
                }
                const group = articleGroups.get(key);
                group.jobs.push(job);
                if (parseJobTime(job.scheduled_at) !== null) {
                    const current = parseJobTime(group.scheduledAt);
                    const next = parseJobTime(job.scheduled_at);
                    if (current === null || next < current) {
                        group.scheduledAt = job.scheduled_at;
                    }
                }
                if (parseJobTime(job.created_at) !== null) {
                    const current = parseJobTime(group.createdAt);
                    const next = parseJobTime(job.created_at);
                    if (current === null || next < current) {
                        group.createdAt = job.created_at;
                    }
                }
                if (job.status === 'pending') {
                    group.representativeJobId = job.id;
                }
            } else {
                singles.push({ type: 'single', job });
            }
        });

        const rows = [...singles, ...articleGroups.values()];
        rows.sort((a, b) => {
            const slotA = a.type === 'single' ? a.job.scheduled_at : a.scheduledAt;
            const slotB = b.type === 'single' ? b.job.scheduled_at : b.scheduledAt;
            const timeA = parseJobTime(slotA);
            const timeB = parseJobTime(slotB);
            if (timeA !== null && timeB !== null && timeA !== timeB) return timeA - timeB;
            if (timeA !== null && timeB === null) return -1;
            if (timeA === null && timeB !== null) return 1;
            const createdA = parseJobTime(a.type === 'single' ? a.job.created_at : a.createdAt) || 0;
            const createdB = parseJobTime(b.type === 'single' ? b.job.created_at : b.createdAt) || 0;
            return createdA - createdB;
        });
        return rows;
    }

    function uniquePlatformsFromJobs(jobs) {
        const seen = new Set();
        const out = [];
        jobs.forEach((job) => {
            const platform = job.platform;
            if (!platform || seen.has(platform)) return;
            seen.add(platform);
            out.push(platform);
        });
        return out;
    }

    function renderPlatformChips(jobs) {
        const byPlatform = new Map();
        jobs.forEach((job) => {
            const key = job.platform || '';
            if (!key) return;
            if (!byPlatform.has(key)) byPlatform.set(key, []);
            byPlatform.get(key).push(job);
        });
        return [...byPlatform.values()].map((group) => {
            const job = group.find((item) => item.status === 'uploading') || group[0];
            const platform = esc(job.platform_display_name || job.platform || '—');
            const account = job.account_nickname ? ` · ${esc(job.account_nickname)}` : '';
            const dup = group.length > 1 ? ` <span class="chip-dup">×${group.length}</span>` : '';
            return `<span class="platform-chip">${platform}${account}${dup}<span class="chip-status">${esc(statusLabel(job.status))}</span></span>`;
        }).join('');
    }

    function renderRowActions(jobId, canReschedule, canCancel, options = {}) {
        const {
            scheduledAt = '',
            title = '',
            isArticleGroup = false,
            canEditPlatforms = false,
            platforms = [],
            singleOnly = false,
        } = options;
        const parts = [];
        if (canEditPlatforms) {
            parts.push(
                `<button type="button" class="btn btn-soft btn-sm" data-action="platforms"`
                + ` data-job-id="${esc(jobId)}" data-title="${esc(title)}"`
                + ` data-article-group="${isArticleGroup ? '1' : '0'}"`
                + ` data-single-only="${singleOnly ? '1' : '0'}"`
                + ` data-platforms="${esc(platforms.join(','))}">平台</button>`
            );
        }
        if (canReschedule) {
            parts.push(
                `<button type="button" class="btn btn-soft btn-sm" data-action="reschedule"`
                + ` data-job-id="${esc(jobId)}" data-title="${esc(title)}"`
                + ` data-scheduled-at="${esc(scheduledAt || '')}"`
                + ` data-article-group="${isArticleGroup ? '1' : '0'}">改期</button>`
            );
        }
        if (canCancel) {
            parts.push(`<button type="button" class="btn btn-soft btn-sm" data-action="cancel" data-job-id="${esc(jobId)}">取消</button>`);
        }
        return parts.length ? `<div class="queue-actions">${parts.join('')}</div>` : '—';
    }

    function renderQueueRows(rows) {
        if (!rows.length) {
            return '<tr><td colspan="6" class="empty-cell">当前没有待发布任务</td></tr>';
        }

        return rows.map((row) => {
            if (row.type === 'single') {
                const job = row.job;
                const platform = esc(job.platform_display_name || job.platform || '—');
                const account = job.account_nickname
                    ? `<div class="small text-muted">${esc(job.account_nickname)}</div>`
                    : '';
                return `
                <tr>
                    <td><button type="button" class="link-title" data-preview-kind="job" data-preview-id="${esc(job.id)}" title="${esc(job.title)}">${esc(job.title)}</button></td>
                    <td>${platform}${account}</td>
                    <td><span class="${statusClass(job.status)}">${esc(statusLabel(job.status))}</span></td>
                    <td>${esc(formatSchedule(job))}</td>
                    <td>${job.created_at ? esc(formatBeijingDateTime(job.created_at)) : '—'}</td>
                    <td>${renderRowActions(
                        job.id,
                        job.status === 'pending',
                        ACTIVE_STATUSES.has(job.status),
                        {
                            scheduledAt: job.scheduled_at || '',
                            title: job.title || '',
                            isArticleGroup: false,
                            canEditPlatforms: ACTIVE_STATUSES.has(job.status),
                            platforms: job.platform ? [job.platform] : [],
                            singleOnly: true,
                        },
                    )}</td>
                </tr>`;
            }

            const hasPending = row.jobs.some((job) => job.status === 'pending');
            const groupStatus = row.jobs.some((job) => job.status === 'uploading') ? 'uploading' : 'pending';
            const scheduleText = hasPending
                ? (row.scheduledAt ? formatBeijingDateTime(row.scheduledAt) : '尽快')
                : '—';
            return `
            <tr data-article-group="${esc(row.sourceId)}" data-job-ids="${esc(row.jobs.map((job) => job.id).join(','))}">
                <td>
                    <button type="button" class="link-title" data-preview-kind="job" data-preview-id="${esc(row.representativeJobId)}" title="${esc(row.title)}">${esc(row.title)}</button>
                </td>
                <td><div class="platform-chips">${renderPlatformChips(row.jobs)}</div></td>
                <td><span class="${statusClass(groupStatus)}">${esc(statusLabel(groupStatus))}</span></td>
                <td>${esc(scheduleText)}</td>
                <td>${row.createdAt ? esc(formatBeijingDateTime(row.createdAt)) : '—'}</td>
                <td>${renderRowActions(
                    row.representativeJobId,
                    hasPending,
                    row.jobs.some((job) => ACTIVE_STATUSES.has(job.status)),
                    {
                        scheduledAt: row.scheduledAt || '',
                        title: row.title || '',
                        isArticleGroup: true,
                        canEditPlatforms: row.jobs.some((job) => ACTIVE_STATUSES.has(job.status)),
                        platforms: uniquePlatformsFromJobs(row.jobs),
                        singleOnly: false,
                    },
                )}</td>
            </tr>`;
        }).join('');
    }

    function updateSummary(jobs) {
        const pending = jobs.filter((job) => job.status === 'pending').length;
        const uploading = jobs.filter((job) => job.status === 'uploading').length;
        document.getElementById('pendingCount').textContent = String(pending);
        document.getElementById('uploadingCount').textContent = String(uploading);

        const nextJob = jobs
            .filter((job) => job.status === 'pending' && job.scheduled_at)
            .slice()
            .sort((a, b) => (parseJobTime(a.scheduled_at) || 0) - (parseJobTime(b.scheduled_at) || 0))[0];

        document.getElementById('nextPublishText').textContent = nextJob
            ? `${formatBeijingDateTime(nextJob.scheduled_at)}（${nextJob.title}）`
            : (pending ? '有任务等待发布，但未设置定时' : '—');

        document.getElementById('queueHint').textContent = jobs.length
            ? `共 ${jobs.length} 条活跃任务`
            : '';
    }

    async function checkHealth() {
        const banner = document.getElementById('workerBanner');
        if (!banner) return;
        try {
            const resp = await fetch('/api/publishing/health');
            if (!resp.ok) return;
            const data = await resp.json();
            banner.hidden = !!data.worker_reachable;
        } catch (_err) {
            banner.hidden = false;
        }
    }

    function commentStatusLabel(status) {
        const map = {
            failed: '失败',
            pending: '待发',
            posted: '已发',
            skipped: '已跳过',
            unsupported: '不支持',
            none: '—',
        };
        return map[status] || status || '—';
    }

    async function retryPublishJob(jobId, { force = false } = {}) {
        const qs = force ? '?force=true' : '';
        const resp = await fetch(`/api/publishing/jobs/${jobId}/retry${qs}`, { method: 'POST' });
        const data = await resp.json();
        if (!resp.ok) {
            const detail = data.detail || data.message || '重试失败';
            if (!force && String(detail).includes('最大重试')) {
                if (confirm(`${detail}\n\n是否仍要强制重新入队？`)) {
                    return retryPublishJob(jobId, { force: true });
                }
            }
            throw new Error(detail);
        }
        return data;
    }

    async function retryComment(jobId) {
        const resp = await fetch(`/api/publishing/jobs/${jobId}/retry-comment`, { method: 'POST' });
        const data = await resp.json();
        if (!resp.ok) {
            throw new Error(data.detail || data.error || '重试失败');
        }
        if (!data.success) {
            throw new Error(data.error || '首评仍未成功');
        }
    }

    function formatRetryCount(job) {
        const count = Number(job.retry_count) || 0;
        if (count <= 0) return '0';
        return count >= PUBLISH_RETRY_MAX ? `${count}（已达上限，可强制）` : String(count);
    }

    async function loadFailedJobs() {
        const tbody = document.getElementById('failedJobsTableBody');
        const hint = document.getElementById('failedJobsHint');
        if (!tbody) return;
        try {
            const resp = await fetch('/api/publishing/jobs?status=failed&limit=50');
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || '加载失败');
            const jobs = data.jobs || [];
            if (hint) {
                hint.textContent = jobs.length
                    ? `最近 ${jobs.length} 条失败任务（最多显示 50 条）`
                    : '最近没有发布失败的任务';
            }
            if (!jobs.length) {
                tbody.innerHTML = '<tr><td colspan="6" class="empty-cell">暂无失败任务</td></tr>';
                return;
            }
            tbody.innerHTML = jobs.map((job) => {
                const err = (job.error_message || '未知错误').trim();
                return `
                <tr>
                    <td><button type="button" class="link-title" data-preview-kind="job" data-preview-id="${esc(job.id)}" title="${esc(job.title)}">${esc(job.title)}</button></td>
                    <td>${esc(job.platform_display_name || job.platform || '—')}</td>
                    <td class="failed-error-cell" title="${esc(err)}">${esc(err)}</td>
                    <td>${job.finished_at ? esc(formatBeijingDateTime(job.finished_at)) : '—'}</td>
                    <td>${esc(formatRetryCount(job))}</td>
                    <td><button type="button" class="btn btn-soft btn-sm" data-action="retry-publish" data-job-id="${esc(job.id)}">重新入队</button></td>
                </tr>`;
            }).join('');
            bindPublishPreviewTitles(tbody);
        } catch (err) {
            tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">加载失败：${esc(err.message)}</td></tr>`;
        }
    }

    async function loadCommentRetries() {
        const tbody = document.getElementById('commentRetryTableBody');
        if (!tbody) return;
        try {
            const resp = await fetch('/api/publishing/jobs?status=published&comment_status=failed&limit=50');
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || '加载失败');
            const jobs = data.jobs || [];
            if (!jobs.length) {
                tbody.innerHTML = '<tr><td colspan="5" class="empty-cell">暂无待重试首评</td></tr>';
                return;
            }
            tbody.innerHTML = jobs.map((job) => `
                <tr>
                    <td><button type="button" class="link-title" data-preview-kind="job" data-preview-id="${esc(job.id)}" title="${esc(job.title)}">${esc(job.title)}</button></td>
                    <td>${esc(job.platform_display_name || job.platform || '—')}</td>
                    <td>${esc(commentStatusLabel(job.comment_status))}</td>
                    <td>${esc(String(job.comment_retry_count || 0))}</td>
                    <td><button type="button" class="btn btn-soft btn-sm" data-action="retry-comment" data-job-id="${esc(job.id)}">重试首评</button></td>
                </tr>
            `).join('');
        } catch (err) {
            tbody.innerHTML = `<tr><td colspan="5" class="empty-cell">加载失败：${esc(err.message)}</td></tr>`;
        }
    }

    async function loadQueue() {
        const tbody = document.getElementById('queueTableBody');
        try {
            const resp = await fetch('/api/publishing/jobs?status=pending,uploading&limit=200');
            const data = await resp.json();
            if (!resp.ok) throw new Error(data.detail || '加载失败');

            const activeJobs = data.jobs || [];
            const rows = groupQueueJobs(activeJobs);
            updateSummary(activeJobs);
            tbody.innerHTML = renderQueueRows(rows);
            await Promise.all([loadFailedJobs(), loadCommentRetries()]);
        } catch (err) {
            tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">加载失败：${esc(err.message)}</td></tr>`;
        }
    }

    function refreshQueueIfIdle() {
        if (window.publishPreviewOpen) return;
        loadQueue();
        checkHealth();
    }

    function setShellTabActive(active) {
        const nextActive = Boolean(active);
        if (shellTabActive === nextActive) return;
        shellTabActive = nextActive;
        if (!shellTabActive) {
            if (refreshTimer) window.clearInterval(refreshTimer);
            refreshTimer = null;
            return;
        }
        if (!initialized) return;
        if (!initialLoadStarted) {
            startInitialLoad();
            return;
        }
        if (initialLoadPending) {
            refreshAfterInitialLoad = true;
            return;
        }
        refreshQueueIfIdle();
        if (!refreshTimer) refreshTimer = window.setInterval(refreshQueueIfIdle, 5000);
    }

    function startInitialLoad() {
        if (!shellTabActive || initialLoadStarted) return;
        initialLoadStarted = true;
        initialLoadPending = true;
        Promise.all([loadQueue(), checkHealth()]).then(() => {
            initialLoadPending = false;
            if (!shellTabActive) return;
            if (refreshAfterInitialLoad) {
                refreshAfterInitialLoad = false;
                refreshQueueIfIdle();
            }
            if (!refreshTimer) refreshTimer = window.setInterval(refreshQueueIfIdle, 5000);
        });
    }

    function openReschedule(jobId, title, scheduledAt, isArticleGroup) {
        scheduleJobId = jobId;
        scheduleIsArticleGroup = isArticleGroup;
        document.getElementById('scheduleModalTitle').textContent = title || '未命名';
        document.getElementById('scheduleModalNote').textContent = isArticleGroup
            ? '本篇各平台将共用同一发布时间；若勾选顺延，后续自动发布任务会依次后移。'
            : '仅修改本条任务的发布时间。';
        document.getElementById('scheduleDatetime').value = scheduledAt
            ? toBeijingDatetimeLocalValue(scheduledAt)
            : toBeijingDatetimeLocalValue(beijingNowPlusMinutes(60));
        document.getElementById('scheduleCascade').checked = isArticleGroup;
        document.getElementById('scheduleModal').hidden = false;
    }

    function closeRescheduleModal() {
        document.getElementById('scheduleModal').hidden = true;
        scheduleJobId = null;
        scheduleIsArticleGroup = false;
    }

    function accountStatusLabel(status) {
        const map = {
            active: '已登录',
            expired: '需重新登录',
            unknown: '状态未知',
        };
        return map[status] || status || '未登录';
    }

    function accountStatusClass(status) {
        if (status === 'expired') return 'account-status-expired';
        if (!status || status === 'unknown') return 'account-status-missing';
        return '';
    }

    async function ensurePlatformCatalog() {
        const requests = [fetch('/api/publishing/accounts')];
        if (!platformCatalog.length) {
            requests.unshift(fetch('/api/publishing/platforms'));
        }
        const responses = await Promise.all(requests);
        let platformResp;
        let accountResp;
        if (platformCatalog.length) {
            accountResp = responses[0];
        } else {
            [platformResp, accountResp] = responses;
        }

        const accountData = await accountResp.json();
        if (!accountResp.ok) throw new Error(accountData.detail || '加载账号失败');
        accountCatalog = accountData.accounts || [];

        if (platformResp) {
            const platformData = await platformResp.json();
            if (!platformResp.ok) throw new Error(platformData.detail || '加载平台失败');
            platformCatalog = (platformData.platforms || []).filter(
                (item) => item.enabled && item.capabilities?.video_publish,
            );
        }
    }

    function accountForPlatform(platformId) {
        const rows = accountCatalog
            .filter((item) => item.platform === platformId)
            .sort((a, b) => {
                if (a.status === 'active' && b.status !== 'active') return -1;
                if (a.status !== 'active' && b.status === 'active') return 1;
                return 0;
            });
        return rows[0] || null;
    }

    function renderPlatformsChecklist(selectedPlatforms) {
        const selected = new Set(selectedPlatforms);
        const checklist = document.getElementById('platformsChecklist');
        if (!checklist) return;
        checklist.innerHTML = platformCatalog.map((platform) => {
            const platformId = platform.id;
            const account = accountForPlatform(platformId);
            const checked = selected.has(platformId) ? 'checked' : '';
            const optionClass = account ? 'platform-option' : 'platform-option is-missing-account';
            const statusText = account
                ? `${account.nickname || '未命名'} · ${accountStatusLabel(account.status)}`
                : '暂无账号，保存前请先在发布中心登录';
            const statusClass = account ? accountStatusClass(account.status) : 'account-status-missing';
            return `
                <label class="${optionClass}">
                    <input type="checkbox" name="publish-platform" value="${esc(platformId)}" ${checked}>
                    <span class="platform-option-body">
                        <div class="platform-option-title">${esc(platform.display_name || platformId)}</div>
                        <div class="platform-option-meta ${statusClass}">${esc(statusText)}</div>
                    </span>
                </label>
            `;
        }).join('');
    }

    async function openPlatformsModal(jobId, title, selectedPlatforms, isArticleGroup, singleOnly) {
        const modal = document.getElementById('platformsModal');
        const titleEl = document.getElementById('platformsModalTitle');
        const noteEl = document.getElementById('platformsModalNote');
        if (!modal || !titleEl || !noteEl) {
            throw new Error('平台编辑界面未加载，请刷新页面后重试');
        }
        platformsJobId = jobId;
        platformsIsArticleGroup = isArticleGroup;
        platformsSingleOnly = singleOnly;
        titleEl.textContent = title || '未命名';
        noteEl.textContent = singleOnly
            ? '手动任务只能选择一个平台。账号未登录也会保留在队列，发布失败后可重试。'
            : '勾选要发布的平台。同篇文章各平台共用档期；账号未登录也会入队，发布失败后可重试。';
        await ensurePlatformCatalog();
        const uniqueSelected = [...new Set((selectedPlatforms || []).filter(Boolean))];
        renderPlatformsChecklist(uniqueSelected);
        modal.hidden = false;
    }

    function closePlatformsModal() {
        document.getElementById('platformsModal').hidden = true;
        platformsJobId = null;
        platformsIsArticleGroup = false;
        platformsSingleOnly = false;
    }

    function readSelectedPlatforms() {
        const inputs = document.querySelectorAll('#platformsChecklist input[name="publish-platform"]:checked');
        return [...inputs].map((input) => input.value);
    }

    async function savePlatforms() {
        if (!platformsJobId) return;
        const platforms = readSelectedPlatforms();
        if (!platforms.length) {
            alert('请至少选择一个平台');
            return;
        }
        if (platformsSingleOnly && platforms.length !== 1) {
            alert('手动任务只能选择一个平台');
            return;
        }
        const resp = await fetch(`/api/publishing/jobs/${platformsJobId}/platforms`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ platforms }),
        });
        const data = await resp.json();
        if (!resp.ok) {
            alert('保存失败: ' + (data.detail || data.message || resp.statusText));
            return;
        }
        closePlatformsModal();
        await loadQueue();
    }

    async function saveReschedule() {
        if (!scheduleJobId) return;
        const parsed = parseBeijingDatetimeLocal(document.getElementById('scheduleDatetime').value);
        if (!parsed) {
            alert('请选择有效的发布时间');
            return;
        }
        const body = {
            scheduled_at: parsed.toISOString().replace('.000Z', 'Z'),
            cascade: document.getElementById('scheduleCascade').checked,
        };
        const resp = await fetch(`/api/publishing/jobs/${scheduleJobId}/schedule`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        const data = await resp.json();
        if (!resp.ok) {
            alert('改期失败: ' + (data.detail || data.message || resp.statusText));
            return;
        }
        closeRescheduleModal();
        await loadQueue();
    }

    async function cancelJobs(jobIds) {
        const ids = (jobIds || []).filter(Boolean);
        if (!ids.length) return;
        const message = ids.length > 1
            ? `确定取消本篇 ${ids.length} 个平台的发布任务？`
            : '确定取消该任务？';
        if (!confirm(message)) return;
        for (const jobId of ids) {
            const resp = await fetch(`/api/publishing/jobs/${jobId}/cancel`, { method: 'POST' });
            const data = await resp.json();
            if (!resp.ok) {
                alert('取消失败: ' + (data.detail || data.message || resp.statusText));
                return;
            }
        }
        await loadQueue();
    }

    function handleTableClick(event) {
        const button = event.target.closest('button[data-action]');
        if (!button) return;

        const jobId = button.dataset.jobId;
        const action = button.dataset.action;
        const row = button.closest('tr');

        if (action === 'reschedule') {
            openReschedule(
                jobId,
                button.dataset.title || '',
                button.dataset.scheduledAt || '',
                button.dataset.articleGroup === '1',
            );
            return;
        }

        if (action === 'platforms') {
            const selected = (button.dataset.platforms || '')
                .split(',')
                .map((item) => item.trim())
                .filter(Boolean);
            openPlatformsModal(
                jobId,
                button.dataset.title || '',
                selected,
                button.dataset.articleGroup === '1',
                button.dataset.singleOnly === '1',
            ).catch((err) => alert('加载平台失败: ' + err.message));
            return;
        }

        if (action === 'cancel') {
            const groupIds = row?.dataset?.jobIds;
            cancelJobs(groupIds ? groupIds.split(',') : [jobId]);
            return;
        }

        if (action === 'retry-comment' && jobId) {
            retryComment(jobId)
                .then(() => {
                    loadQueue();
                })
                .catch((err) => alert('首评重试失败: ' + err.message));
            return;
        }

        if (action === 'retry-publish' && jobId) {
            retryPublishJob(jobId)
                .then(() => loadQueue())
                .catch((err) => alert('重新入队失败: ' + err.message));
        }
    }

    function bindEvents() {
        document.getElementById('refreshQueueBtn')?.addEventListener('click', () => {
            loadQueue();
            checkHealth();
        });
        document.getElementById('queueTableBody')?.addEventListener('click', handleTableClick);
        document.getElementById('commentRetryTableBody')?.addEventListener('click', handleTableClick);
        document.getElementById('failedJobsTableBody')?.addEventListener('click', handleTableClick);
        document.getElementById('scheduleCancelBtn')?.addEventListener('click', closeRescheduleModal);
        document.getElementById('scheduleSaveBtn')?.addEventListener('click', () => {
            saveReschedule().catch((err) => alert('改期失败: ' + err.message));
        });
        document.getElementById('scheduleModal')?.addEventListener('click', (event) => {
            if (event.target.id === 'scheduleModal') closeRescheduleModal();
        });
        document.getElementById('platformsCancelBtn')?.addEventListener('click', closePlatformsModal);
        document.getElementById('platformsSaveBtn')?.addEventListener('click', () => {
            savePlatforms().catch((err) => alert('保存失败: ' + err.message));
        });
        document.getElementById('platformsModal')?.addEventListener('click', (event) => {
            if (event.target.id === 'platformsModal') closePlatformsModal();
        });
        document.getElementById('platformsChecklist')?.addEventListener('change', (event) => {
            if (!platformsSingleOnly) return;
            const input = event.target;
            if (!input || input.name !== 'publish-platform' || !input.checked) return;
            document.querySelectorAll('#platformsChecklist input[name="publish-platform"]').forEach((node) => {
                if (node !== input) node.checked = false;
            });
        });
    }

    function init() {
        initialized = true;
        bindEvents();
        bindPublishPreviewTitles(document.getElementById('queueTableBody'));
        bindPublishPreviewTitles(document.getElementById('commentRetryTableBody'));
        bindPublishPreviewTitles(document.getElementById('failedJobsTableBody'));
        startInitialLoad();
        window.addEventListener('beforeunload', () => {
            if (refreshTimer) window.clearInterval(refreshTimer);
        });
    }

    window.addEventListener('message', (event) => {
        if (event.origin !== window.location.origin || event.source !== window.parent) return;
        if (event.data?.type !== 'ainews-tab-visibility') return;
        setShellTabActive(event.data.active);
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
