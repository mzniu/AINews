(function () {
    const STEP_LABELS = {
        score_images: '评估配图',
        generate_content: '生成文案',
        prepare_video: '准备视频数据',
        clean_watermarks: '去水印',
        render_video: '渲染视频',
        render_cover: '渲染封面',
        prepend_cover_intro: '封面片头',
    };

    const STATUS_LABEL = {
        pending: '排队中',
        running: '执行中',
        succeeded: '已成功',
        failed: '失败',
    };

    const PAGE_SIZE = 50;

    let selectedJobId = null;
    let filterArticleId = null;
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

    function formatPrepStepDetail(data) {
        if (data == null) return '—';
        if (typeof data !== 'object') return String(data);
        if (data.error) return String(data.error);
        if (data.skipped) {
            const bits = ['已跳过'];
            if (data.reason) bits.push(String(data.reason));
            if (data.detail) bits.push(String(data.detail));
            return bits.join(' · ');
        }
        if (data.success === false) return String(data.error || '失败');
        const parts = [];
        if (data.video_path) parts.push('视频已生成');
        if (data.auto_selected_count != null) parts.push(`配图 ${data.auto_selected_count}`);
        if (data.renderable_count != null) parts.push(`可渲染 ${data.renderable_count}`);
        if (data.image_selection?.reason) parts.push(String(data.image_selection.reason).slice(0, 200));
        if (data.reused_existing_draft) parts.push('复用文案');
        if (parts.length) return parts.join(' · ');
        try {
            return JSON.stringify(data).slice(0, 240);
        } catch (_) {
            return '完成';
        }
    }

    function formatStepsBlock(result) {
        if (!result || typeof result !== 'object') return '<p class="text-muted small">暂无流水线步骤记录。</p>';
        const steps = result.steps && typeof result.steps === 'object' ? result.steps : {};
        const errors = Array.isArray(result.errors) ? result.errors : [];
        let html = '';
        if (errors.length) {
            html += `<div class="text-danger small mb-2"><strong>错误</strong><ul class="mb-0 pl-3">${errors.map((e) => `<li>${esc(e)}</li>`).join('')}</ul></div>`;
        }
        const keys = Object.keys(steps);
        if (!keys.length) {
            html += '<p class="text-muted small mb-0">尚无步骤数据（任务可能仍在队列中）。</p>';
            return html;
        }
        const lines = keys.map((key) => {
            const label = STEP_LABELS[key] || key;
            return `${label}: ${formatPrepStepDetail(steps[key])}`;
        });
        html += `<pre class="job-steps">${esc(lines.join('\n'))}</pre>`;
        return html;
    }

    async function api(path, options) {
        const res = await fetch(path, options);
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || res.statusText || '请求失败');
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
        const pending = data?.media_pending_count;
        const running = data?.media_running_count;
        const queueBits = [];
        if (typeof running === 'number') queueBits.push(`执行中任务 ${running}`);
        if (typeof pending === 'number') queueBits.push(`排队 ${pending}`);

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
                parts.push('排队任务不会推进，可尝试「重启 Worker」或重启 AINews 应用');
            }
            if (!ok && mode === 'separate') {
                parts.push('请运行 python -m services.ingestion.worker');
            }
            hintEl.textContent = parts.join(' · ') || '';
        }

        if (restartBtn) {
            const canRestart = !!data?.restart_supported;
            restartBtn.disabled = !canRestart;
            restartBtn.title = canRestart
                ? '重启内嵌出片 Worker（不影响已登录状态）'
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
                '确定重启出片 Worker？\n进行中的流水线可能中断；排队任务会在 Worker 恢复后继续。'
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

    function rowTitle(job) {
        const title = job.article_title || '(无标题)';
        const href = `/ingestion-library?article_id=${encodeURIComponent(job.article_id)}`;
        return `<a class="job-title-link" href="${href}" title="在资讯库打开">${esc(title)}</a>
            <div class="small text-muted">ID ${esc(job.article_id)}</div>`;
    }

    function renderTable(items) {
        const body = $('jobsTableBody');
        if (!items.length) {
            body.innerHTML = '<tr><td colspan="5" class="empty-cell">暂无出片任务</td></tr>';
            return;
        }
        body.innerHTML = items
            .map((job) => {
                const selected = job.id === selectedJobId ? ' selected' : '';
                const created = job.created_at ? formatBeijingDateTime(job.created_at) : '—';
                const trigger = (job.trigger_reason || '—').slice(0, 48);
                const retryDisabled =
                    job.status === 'pending' || job.status === 'running' ? ' disabled' : '';
                const retryTitle =
                    job.status === 'pending' || job.status === 'running'
                        ? '排队或执行中的任务请先停止后再重试'
                        : '按资讯库「重新出片」规则再次入队';
                return `<tr class="job-row${selected}" data-job-id="${esc(job.id)}">
                    <td>${statusPill(job.status)}</td>
                    <td>${rowTitle(job)}</td>
                    <td class="small text-muted">${esc(trigger)}</td>
                    <td class="small text-muted">${esc(created)}</td>
                    <td class="col-actions">
                        <button type="button" class="btn btn-soft btn-sm job-retry-btn"${retryDisabled}
                            data-job-id="${esc(job.id)}" title="${esc(retryTitle)}">重试</button>
                    </td>
                </tr>`;
            })
            .join('');
        body.querySelectorAll('.job-row').forEach((row) => {
            row.addEventListener('click', (e) => {
                if (e.target.closest('a') || e.target.closest('.job-retry-btn')) return;
                selectJob(row.dataset.jobId);
            });
        });
        body.querySelectorAll('.job-retry-btn').forEach((btn) => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                if (btn.disabled) return;
                retryJob(btn.dataset.jobId).catch(alertError);
            });
        });
    }

    function updateSummary(data) {
        $('runningCount').textContent = String(data.running_count ?? '—');
        $('pendingCount').textContent = String(data.pending_count ?? '—');
        listTotal = data.total ?? jobsCache.length;
        $('listTotal').textContent = String(listTotal);
        const status = $('statusFilter').value;
        $('filterHint').textContent = status ? STATUS_LABEL[status] || status : '全部';
        const loadMoreBtn = $('loadMoreJobsBtn');
        if (loadMoreBtn) {
            loadMoreBtn.hidden = jobsCache.length >= listTotal;
        }
    }

    async function fetchJobsPage(offset, append) {
        const status = $('statusFilter').value;
        const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
        if (status) params.set('status', status);
        if (filterArticleId) params.set('article_id', filterArticleId);
        const data = await api('/api/ingestion/media-jobs?' + params.toString());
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
        if (selectedJobId && !jobsCache.some((j) => j.id === selectedJobId)) {
            selectedJobId = jobsCache[0]?.id || null;
        }
        if (!selectedJobId && jobsCache.length) {
            const active = jobsCache.find((j) => j.status === 'running' || j.status === 'pending');
            selectedJobId = active ? active.id : jobsCache[0].id;
        }
        if (selectedJobId) {
            await loadDetail(selectedJobId, { preserveScroll: true });
        }
    }

    async function loadMore() {
        if (jobsCache.length >= listTotal) return;
        await fetchJobsPage(listOffset, true);
    }

    async function retryJob(jobId) {
        if (!jobId) return;
        const job = jobsCache.find((j) => j.id === jobId);
        if (job && (job.status === 'pending' || job.status === 'running')) {
            window.alert('排队或执行中的任务请先点「停止任务」后再重试');
            return;
        }
        if (!window.confirm('为该文章重新入队出片流水线？（已有文案时不会自动覆盖）')) return;
        const data = await postJson(`/api/ingestion/media-jobs/${encodeURIComponent(jobId)}/retry`);
        if (data.already_running) {
            window.alert('该文章已有出片任务在排队或执行中');
        } else if (data.job_id) {
            selectedJobId = data.job_id;
        }
        await loadList();
    }

    async function cancelSelectedJob() {
        if (!selectedJobId) return;
        const job = jobsCache.find((j) => j.id === selectedJobId);
        if (!job || (job.status !== 'pending' && job.status !== 'running')) {
            window.alert('仅排队中或执行中的任务可取消');
            return;
        }
        const msg =
            job.status === 'running'
                ? '该任务正在执行，取消后状态会标记为失败，但当前流水线可能仍会跑完。确定取消？'
                : '确定取消该排队任务？';
        if (!window.confirm(msg)) return;
        await postJson(`/api/ingestion/media-jobs/${encodeURIComponent(selectedJobId)}/cancel`);
        await loadList();
    }

    async function loadDetail(jobId, opts = {}) {
        selectedJobId = jobId;
        document.querySelectorAll('.job-row').forEach((row) => {
            row.classList.toggle('selected', row.dataset.jobId === jobId);
        });
        $('detailJobId').textContent = jobId;
        if (!opts.preserveScroll) {
            $('jobDetailBody').innerHTML = '<p class="text-muted small">加载中…</p>';
        }
        const [detailRes, logRes] = await Promise.all([
            api(`/api/ingestion/media-jobs/${encodeURIComponent(jobId)}`),
            api(`/api/ingestion/media-jobs/${encodeURIComponent(jobId)}/logs?lines=500`).catch(() => ({
                text: '',
                matched_lines: 0,
            })),
        ]);
        const job = detailRes.job || {};
        const result = job.pipeline_result || job.video_prep_status || null;
        const article = job.article || {};
        const meta = [
            ['任务 ID', job.id],
            ['文章 ID', job.article_id],
            ['状态', STATUS_LABEL[job.status] || job.status],
            ['触发', job.trigger_reason || '—'],
            ['创建', job.created_at ? formatBeijingDateTime(job.created_at) : '—'],
            ['开始', job.started_at ? formatBeijingDateTime(job.started_at) : '—'],
            ['结束', job.finished_at ? formatBeijingDateTime(job.finished_at) : '—'],
            ['模板', (result && result.render_template_id) || job.render_template_id || '—'],
            ['版式', (result && result.layout_kind) || job.layout_kind || '—'],
        ];
        if (job.error_message) meta.push(['任务错误', job.error_message]);

        const canCancel = job.status === 'pending' || job.status === 'running';
        const canRetry = !canCancel;
        const cancelBtn = canCancel
            ? `<button type="button" class="btn btn-soft btn-sm text-danger" id="cancelJobBtn">停止任务</button>`
            : '';
        const retryBtn = canRetry
            ? `<button type="button" class="btn btn-soft btn-sm" id="retryJobBtn">重试出片</button>`
            : '';
        const runningNote =
            job.status === 'pending' || job.status === 'running'
                ? '<p class="small text-warning">任务执行中，步骤与日志将随 worker 推进更新；请保持 ingestion worker 运行。</p>'
                : '';

        const logText = (logRes.text || '').trim();
        const logBlock = logText
            ? `<h3 class="h6 mt-3">相关日志 <span class="text-muted small">(${logRes.matched_lines || 0} 行)</span></h3>
               <pre class="job-log-view">${esc(logText)}</pre>`
            : `<h3 class="h6 mt-3">相关日志</h3><p class="small text-muted">未在 data/logs 中找到包含本任务或文章 ID 的日志行。</p>`;

        $('jobDetailBody').innerHTML = `
            <div class="detail-actions">${cancelBtn}${retryBtn}</div>
            ${runningNote}
            <div class="job-meta-grid">
                ${meta.map(([k, v]) => `<div><span class="text-muted">${esc(k)}</span><br>${esc(String(v).slice(0, 500))}</div>`).join('')}
            </div>
            <p class="mb-1"><a href="/ingestion-library?article_id=${encodeURIComponent(job.article_id)}">在资讯库查看文章</a>
            · <a href="/system-logs">系统日志</a></p>
            <h3 class="h6 mt-2">流水线步骤</h3>
            ${formatStepsBlock(result)}
            ${logBlock}
        `;
        const cancelEl = document.getElementById('cancelJobBtn');
        if (cancelEl) {
            cancelEl.addEventListener('click', () => cancelSelectedJob().catch(alertError));
        }
        const retryEl = document.getElementById('retryJobBtn');
        if (retryEl) {
            retryEl.addEventListener('click', () => retryJob(jobId).catch(alertError));
        }
    }

    function selectJob(jobId) {
        loadDetail(jobId).catch((err) => {
            $('jobDetailBody').innerHTML = `<p class="text-danger small">${esc(err.message)}</p>`;
        });
    }

    function scheduleRefresh() {
        if (refreshTimer) clearInterval(refreshTimer);
        refreshTimer = null;
        if (shellTabActive && $('autoRefreshCheck').checked) {
            refreshTimer = setInterval(() => {
                loadList().catch(() => {});
                loadWorkerHealth().catch(() => {});
            }, 4000);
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
        initialLoadPromise = Promise.all([loadWorkerHealth(), loadList()])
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

    function initFromQuery() {
        const params = new URLSearchParams(window.location.search);
        const jobId = params.get('job_id');
        const articleId = params.get('article_id');
        if (jobId) selectedJobId = jobId;
        if (articleId) {
            filterArticleId = articleId;
            $('statusFilter').value = '';
        }
    }

    window.addEventListener('message', (event) => {
        if (event.origin !== window.location.origin || event.source !== window.parent) return;
        if (event.data?.type !== 'ainews-tab-visibility') return;
        setShellTabActive(event.data.active);
    });

    document.addEventListener('DOMContentLoaded', () => {
        initialized = true;
        initFromQuery();
        $('refreshJobsBtn').addEventListener('click', () => loadList().catch(alertError));
        $('loadMoreJobsBtn').addEventListener('click', () => loadMore().catch(alertError));
        $('statusFilter').addEventListener('change', () => loadList().catch(alertError));
        $('autoRefreshCheck').addEventListener('change', scheduleRefresh);
        $('refreshWorkerBtn')?.addEventListener('click', () => loadWorkerHealth().catch(alertError));
        $('restartWorkerBtn')?.addEventListener('click', () => restartWorker().catch(alertError));
        startInitialLoad();
    });

    function alertError(err) {
        window.alert(err.message || String(err));
    }
})();
