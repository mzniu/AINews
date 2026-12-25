(function () {
    const STATUS_LABEL = {
        pending: '排队中',
        running: '执行中',
        succeeded: '已成功',
        failed: '失败',
        cancelled: '已取消',
    };

    const TYPE_LABEL = {
        scheduled: '定时抓取',
        manual: '手动抓取',
        hot_radar_discovery: '热榜发现',
        article_recrawl: '重新抓取',
    };

    const PAGE_SIZE = 50;

    let selectedJobId = null;
    let refreshTimer = null;
    let shellTabActive = window.parent === window;
    let initialized = false;
    let initialLoadPromise = null;
    let initialLoadPending = false;
    let refreshAfterInitialLoad = false;
    let jobsCache = [];
    let listOffset = 0;
    let listTotal = 0;
    let workerHealth = null;

    function $(id) {
        return document.getElementById(id);
    }

    function esc(text) {
        return String(text ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/"/g, '&quot;');
    }

    function statusPill(status) {
        const label = STATUS_LABEL[status] || status || '—';
        const cls = STATUS_LABEL[status] ? status : 'pending';
        return `<span class="status-pill ${cls}">${esc(label)}</span>`;
    }

    function typeLabel(jobType) {
        return TYPE_LABEL[jobType] || jobType || '—';
    }

    async function api(path, options) {
        const res = await fetch(path, options);
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            const detail = data.detail;
            const message = typeof detail === 'string' ? detail : res.statusText || '请求失败';
            throw new Error(message);
        }
        return data;
    }

    function postJson(path) {
        return api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' } });
    }

    function formatHeartbeatAge(sec) {
        if (sec == null || Number.isNaN(sec)) return '无心跳记录';
        const s = Math.round(sec);
        if (s < 60) return `${s} 秒前`;
        const m = Math.floor(s / 60);
        return `${m} 分钟前`;
    }

    function renderWorkerStatus(data) {
        const card = $('workerStatusCard');
        const textEl = $('workerStatusText');
        const hintEl = $('workerStatusHint');
        const restartBtn = $('restartWorkerBtn');
        if (!card || !textEl) return;

        workerHealth = data || null;
        const ok = !!data?.worker_reachable;
        const mode = data?.worker_mode || 'embedded';
        const modeLabel = mode === 'separate' ? '独立进程' : '内嵌';
        const heartbeat = formatHeartbeatAge(data?.heartbeat_age_sec);
        const queueBits = [];
        if (typeof data?.crawl_running_count === 'number') queueBits.push(`执行中 ${data.crawl_running_count}`);
        if (typeof data?.crawl_pending_count === 'number') queueBits.push(`排队 ${data.crawl_pending_count}`);
        if (typeof data?.crawl_running_count === 'number' && typeof data?.crawl_concurrency === 'number') {
            queueBits.push(`抓取并行 ${data.crawl_running_count}/${data.crawl_concurrency}`);
        }

        card.classList.remove('is-ok', 'is-warn');
        card.classList.add(ok ? 'is-ok' : 'is-warn');
        textEl.innerHTML = ok
            ? `✅ 运行中（${modeLabel}） · 心跳 ${esc(heartbeat)}`
            : `⚠️ 未就绪（${modeLabel}） · 心跳 ${esc(heartbeat)}`;

        if (hintEl) {
            const parts = [];
            if (queueBits.length) parts.push(queueBits.join(' · '));
            if (data?.poll_interval_sec) parts.push(`轮询 ${data.poll_interval_sec}s`);
            if (!ok && mode === 'embedded') {
                parts.push('排队任务不会推进，可点「重启 Worker」');
            }
            if (!ok && mode === 'separate') {
                parts.push('请运行 python -m services.ingestion.worker');
            }
            hintEl.textContent = parts.join(' · ');
        }

        if (restartBtn) {
            const canRestart = !!data?.restart_supported;
            restartBtn.disabled = !canRestart;
            restartBtn.title = canRestart
                ? '重启内嵌抓取 Worker。出片队列共用这个进程。'
                : '独立 Worker 需在终端中手动重启进程';
        }
    }

    async function loadWorkerHealth() {
        try {
            const data = await api('/api/ingestion/health');
            renderWorkerStatus(data);
        } catch (err) {
            const card = $('workerStatusCard');
            if (card) card.classList.add('is-warn');
            const textEl = $('workerStatusText');
            if (textEl) textEl.textContent = '无法检测 Worker：' + (err.message || String(err));
        }
    }

    async function restartWorker() {
        const btn = $('restartWorkerBtn');
        if (!workerHealth?.restart_supported) {
            window.alert('当前为独立 Worker 模式，请在终端运行：python -m services.ingestion.worker');
            return;
        }
        if (
            !window.confirm(
                '确定重启抓取 Worker？\n排队任务会在恢复后开始执行。正在跑的那一条可能还会在后台写完。出片队列共用这个 Worker。'
            )
        ) {
            return;
        }
        if (btn) btn.disabled = true;
        try {
            const data = await postJson('/api/ingestion/worker/restart');
            renderWorkerStatus(data);
            window.alert(data.message || 'Worker 已重启');
            await loadList();
        } catch (err) {
            window.alert(err.message || String(err));
            await loadWorkerHealth();
        } finally {
            if (btn && workerHealth?.restart_supported) btn.disabled = false;
        }
    }

    function filterHint() {
        const bits = [];
        const status = $('statusFilter').value;
        const jobType = $('typeFilter').value;
        const source = $('sourceFilter');
        if (status) bits.push(STATUS_LABEL[status] || status);
        if (jobType) bits.push(typeLabel(jobType));
        if (source && source.value) {
            const selected = source.options[source.selectedIndex];
            bits.push(selected ? selected.textContent : source.value);
        }
        return bits.join(' · ') || '全部';
    }

    function renderTable(items) {
        const body = $('jobsTableBody');
        if (!items.length) {
            body.innerHTML = '<tr><td colspan="5" class="empty-cell">暂无抓取任务</td></tr>';
            return;
        }
        body.innerHTML = items
            .map((job) => {
                const selected = job.id === selectedJobId ? ' selected' : '';
                const created = job.created_at ? formatBeijingDateTime(job.created_at) : '—';
                const source = job.source_name || job.source_id || '—';
                return `<tr class="job-row${selected}" data-job-id="${esc(job.id)}">
                    <td>${statusPill(job.status)}</td>
                    <td class="small">${esc(typeLabel(job.job_type))}</td>
                    <td class="small">${esc(source)}</td>
                    <td class="small text-muted">${esc(job.excerpt || '—')}</td>
                    <td class="small text-muted">${esc(created)}</td>
                </tr>`;
            })
            .join('');
        body.querySelectorAll('.job-row').forEach((row) => {
            row.addEventListener('click', () => selectJob(row.dataset.jobId));
        });
    }

    function updateSummary(data) {
        $('runningCount').textContent = String(data.running_count ?? '—');
        $('pendingCount').textContent = String(data.pending_count ?? '—');
        listTotal = data.total ?? jobsCache.length;
        $('listTotal').textContent = String(listTotal);
        $('filterHint').textContent = filterHint();
        const loadMoreBtn = $('loadMoreJobsBtn');
        if (loadMoreBtn) loadMoreBtn.hidden = jobsCache.length >= listTotal;
    }

    async function fetchJobsPage(offset, append) {
        const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
        const status = $('statusFilter').value;
        const jobType = $('typeFilter').value;
        const sourceId = $('sourceFilter').value;
        if (status) params.set('status', status);
        if (jobType) params.set('job_type', jobType);
        if (sourceId) params.set('source_id', sourceId);
        const data = await api('/api/ingestion/crawl-jobs?' + params.toString());
        const items = data.items || [];
        jobsCache = append ? jobsCache.concat(items) : items;
        listOffset = offset + items.length;
        updateSummary(data);
        renderTable(jobsCache);
        return data;
    }

    async function loadList() {
        listOffset = 0;
        await fetchJobsPage(0, false);
        if (selectedJobId && !jobsCache.some((job) => job.id === selectedJobId)) {
            selectedJobId = jobsCache[0]?.id || null;
        }
        if (!selectedJobId && jobsCache.length) {
            const active = jobsCache.find((job) => job.status === 'running' || job.status === 'pending');
            selectedJobId = active ? active.id : jobsCache[0].id;
        }
        if (selectedJobId) await loadDetail(selectedJobId);
    }

    async function loadMore() {
        if (jobsCache.length >= listTotal) return;
        await fetchJobsPage(listOffset, true);
    }

    function resultBlock(result) {
        if (!result || typeof result !== 'object') return '';
        const lines = [
            `看到 ${result.seen ?? '—'}`,
            `新增 ${result.new ?? '—'}`,
            `跳过 ${result.skipped ?? '—'}`,
            `失败 ${result.failed ?? '—'}`,
        ];
        if (result.duration_sec != null) lines.push(`耗时 ${result.duration_sec} 秒`);
        const errors = Array.isArray(result.errors) ? result.errors : [];
        let html = `<pre class="job-steps">${esc(lines.join('\n'))}</pre>`;
        if (errors.length) {
            html += `<div class="text-danger small"><strong>错误</strong><ul class="mb-0 pl-3">${errors
                .slice(0, 8)
                .map((item) => `<li>${esc(typeof item === 'string' ? item : JSON.stringify(item))}</li>`)
                .join('')}</ul></div>`;
        }
        return html;
    }

    async function loadDetail(jobId) {
        selectedJobId = jobId;
        renderTable(jobsCache);
        $('detailJobId').textContent = jobId;
        const data = await api(`/api/ingestion/crawl-jobs/${encodeURIComponent(jobId)}`);
        const job = data.job || {};
        const created = job.created_at ? formatBeijingDateTime(job.created_at) : '—';
        const started = job.started_at ? formatBeijingDateTime(job.started_at) : '—';
        const heartbeat = job.heartbeat_at ? formatBeijingDateTime(job.heartbeat_at) : '—';
        const finished = job.finished_at ? formatBeijingDateTime(job.finished_at) : '—';
        const error = job.error_message
            ? `<p class="text-danger small"><strong>错误</strong> ${esc(job.error_message)}</p>`
            : '';
        const link = job.url
            ? `<p class="small"><a href="${esc(job.url)}" target="_blank" rel="noreferrer">${esc(job.url)}</a></p>`
            : '';
        const progress = String(job.progress_log || '').trim();
        const logBlock = progress
            ? `<h3 class="h6 mt-3">详细日志</h3><pre class="job-log-view" id="jobProgressLog">${esc(progress)}</pre>`
            : '<h3 class="h6 mt-3">详细日志</h3><p class="small text-muted">还没有步骤记录。任务开始后，拉列表、抓正文、下载配图和入库会逐行出现在这里。</p>';
        $('jobDetailBody').innerHTML = `
            <p class="mb-1">${statusPill(job.status)} <span class="small">${esc(typeLabel(job.job_type))}</span></p>
            <p class="small mb-1"><strong>${esc(job.source_name || job.source_id || '—')}</strong></p>
            ${job.title ? `<p class="small mb-1">${esc(job.title)}</p>` : ''}
            ${link}
            <p class="small text-muted mb-2">创建 ${esc(created)} · 开始 ${esc(started)} · 心跳 ${esc(heartbeat)} · 结束 ${esc(finished)}</p>
            ${error}
            ${logBlock}
            ${resultBlock(job.result)}
            ${job.payload_text ? `<pre class="job-steps">${esc(job.payload_text)}</pre>` : '<p class="text-muted small">没有附加参数。</p>'}
        `;
        const logEl = document.getElementById('jobProgressLog');
        if (logEl) logEl.scrollTop = logEl.scrollHeight;
    }

    function selectJob(jobId) {
        loadDetail(jobId).catch((err) => {
            $('jobDetailBody').innerHTML = `<p class="text-danger small">${esc(err.message)}</p>`;
        });
    }

    async function loadSources() {
        const select = $('sourceFilter');
        if (!select) return;
        try {
            const rows = await api('/api/ingestion/sources');
            const items = Array.isArray(rows) ? rows : [];
            const options = ['<option value="">全部来源</option>'].concat(
                items.map(
                    (row) =>
                        `<option value="${esc(row.id)}">${esc(row.display_name || row.id)}</option>`
                )
            );
            select.innerHTML = options.join('');
        } catch (_) {
            /* 来源列表失败时仍可按状态查看任务 */
        }
    }

    function scheduleRefresh() {
        if (refreshTimer) clearInterval(refreshTimer);
        refreshTimer = null;
        if (shellTabActive && $('autoRefreshCheck').checked) {
            refreshTimer = setInterval(() => {
                loadList().catch(() => {});
                loadWorkerHealth().catch(() => {});
            }, 8000);
        }
    }

    function setShellTabActive(active) {
        const nextActive = Boolean(active);
        if (shellTabActive === nextActive) return;
        shellTabActive = nextActive;
        if (!shellTabActive) {
            if (refreshTimer) clearInterval(refreshTimer);
            refreshTimer = null;
            return;
        }
        if (!initialized) return;
        if (!initialLoadPromise) {
            startInitialLoad();
            return;
        }
        if (initialLoadPending) {
            refreshAfterInitialLoad = true;
            return;
        }
        loadList().catch(() => {});
        loadWorkerHealth().catch(() => {});
        scheduleRefresh();
    }

    function startInitialLoad() {
        if (initialLoadPromise || !shellTabActive) return;
        initialLoadPending = true;
        initialLoadPromise = loadSources()
            .then(() => loadWorkerHealth())
            .then(() => loadList())
            .then(() => {
                initialLoadPending = false;
                if (shellTabActive && refreshAfterInitialLoad) {
                    refreshAfterInitialLoad = false;
                    loadList().catch(() => {});
                    loadWorkerHealth().catch(() => {});
                }
                scheduleRefresh();
            })
            .catch((err) => {
                initialLoadPending = false;
                initialLoadPromise = null;
                alertError(err);
            });
    }

    function alertError(err) {
        window.alert(err.message || String(err));
    }

    window.addEventListener('message', (event) => {
        if (event.origin !== window.location.origin || event.source !== window.parent) return;
        if (event.data?.type !== 'ainews-tab-visibility') return;
        setShellTabActive(event.data.active);
    });

    document.addEventListener('DOMContentLoaded', () => {
        initialized = true;
        $('refreshJobsBtn').addEventListener('click', () => loadList().catch(alertError));
        $('loadMoreJobsBtn').addEventListener('click', () => loadMore().catch(alertError));
        $('statusFilter').addEventListener('change', () => loadList().catch(alertError));
        $('typeFilter').addEventListener('change', () => loadList().catch(alertError));
        $('sourceFilter').addEventListener('change', () => loadList().catch(alertError));
        $('autoRefreshCheck').addEventListener('change', scheduleRefresh);
        $('refreshWorkerBtn').addEventListener('click', () => loadWorkerHealth().catch(alertError));
        $('restartWorkerBtn').addEventListener('click', () => restartWorker().catch(alertError));
        startInitialLoad();
    });
})();
