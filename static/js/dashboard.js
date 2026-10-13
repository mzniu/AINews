(function () {
    const SPRITE = '/static/icons/sprites.svg';

    function icon(name) {
        return `<svg class="nav-icon" aria-hidden="true"><use href="${SPRITE}#icon-${name}"/></svg>`;
    }

    function setText(id, value) {
        const el = document.getElementById(id);
        if (el) el.textContent = value ?? '—';
    }

    function setPipelineStep(index, state, sub) {
        const step = document.querySelector(`.pipeline-step[data-step="${index}"]`);
        if (!step) return;
        step.classList.remove('is-done', 'is-active');
        if (state) step.classList.add(state);
        if (sub) {
            const subEl = step.querySelector('.pipeline-sub');
            if (subEl) subEl.textContent = sub;
        }
    }

    async function fetchJson(url) {
        const resp = await fetch(url);
        if (!resp.ok) throw new Error(`${url} ${resp.status}`);
        return resp.json();
    }

    async function loadMetrics() {
        let articlesToday = '—';
        let pending = '—';
        let candidates = '—';
        let views = '—';

        try {
            const articles = await fetchJson('/api/ingestion/articles?limit=1');
            if (typeof articles.total === 'number') {
                articlesToday = String(articles.total);
            }
        } catch (err) {
            console.warn('ingestion articles', err);
        }

        try {
            const jobs = await fetchJson('/api/publishing/jobs?status=pending,uploading&limit=1');
            if (typeof jobs.total === 'number') {
                pending = String(jobs.total);
            } else {
                const list = jobs.items || jobs.jobs || [];
                pending = String(Array.isArray(list) ? list.length : '—');
            }
        } catch (err) {
            console.warn('publish jobs', err);
        }

        try {
            const pool = await fetchJson('/api/publishing/candidates?status=pending&per_page=1');
            candidates = String(pool.total ?? (pool.items || []).length ?? '—');
        } catch (err) {
            console.warn('candidates', err);
        }

        try {
            const summary = await fetchJson('/api/publishing/metrics/summary?days=7');
            const totals = summary.totals || {};
            const totalViews = totals.view_count ?? summary.total_views ?? summary.views ?? summary.play_count;
            if (totalViews != null && totalViews !== '') {
                views = totalViews >= 1000
                    ? `${(totalViews / 1000).toFixed(1)}k`
                    : String(totalViews);
            }
        } catch (err) {
            console.warn('metrics summary', err);
        }

        setText('metricArticles', articlesToday);
        setText('metricPending', pending);
        setText('metricCandidates', candidates);
        setText('metricViews', views);

        setPipelineStep(1, 'is-done', '资讯库');
        setPipelineStep(2, pending !== '0' && pending !== '—' ? 'is-active' : 'is-done', `${pending} 待发布`);
        setPipelineStep(3, 'is-active', '制作中');
        setPipelineStep(4, Number(pending) > 0 ? 'is-active' : '', `队列 ${pending}`);
    }

    function escapeHtml(text) {
        return String(text ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;');
    }

    async function loadHotRadar() {
        const list = document.getElementById('hotTopList');
        if (!list) return;
        try {
            const data = await fetchJson('/api/ingestion/hot-radar');
            const items = Array.isArray(data.items) ? data.items : [];
            if (!items.length) {
                const emptyHint = data.status === 'empty' || data.status === 'disabled'
                    ? '暂无热榜数据，请在<a href="/hot-radar">热榜雷达</a>或设置中刷新'
                    : '暂无热榜数据';
                list.innerHTML = `<li class="text-muted small">${emptyHint}</li>`;
                return;
            }
            const sorted = [...items].sort((a, b) => {
                const heatA = Number(a.heat_value) || 0;
                const heatB = Number(b.heat_value) || 0;
                if (heatB !== heatA) return heatB - heatA;
                return (Number(a.rank) || 99) - (Number(b.rank) || 99);
            });
            list.innerHTML = sorted.slice(0, 5).map((item, idx) => {
                const title = escapeHtml(item.title || '—');
                const board = item.board_label ? `<span class="text-muted small"> · ${escapeHtml(item.board_label)}</span>` : '';
                const link = item.url
                    ? `<a href="${escapeHtml(item.url)}" target="_blank" rel="noopener">${title}</a>`
                    : title;
                return `<li>
                    <span class="hot-rank">${idx + 1}</span>
                    <span>${link}${board}</span>
                </li>`;
            }).join('');
        } catch (err) {
            list.innerHTML = '<li>热榜加载失败</li>';
            console.warn('hot radar', err);
        }
    }

    function statusLabel(status) {
        const map = { uploaded: '已上传', analyzing: '拆解中', analyzed: '已拆解', failed: '失败' };
        return map[status] || status || '—';
    }

    async function loadViralRefRecent() {
        const list = document.getElementById('viralRefRecentList');
        if (!list) return;
        try {
            const data = await fetchJson('/api/viral-ref/jobs?limit=5');
            const jobs = Array.isArray(data.jobs) ? data.jobs : [];
            if (!jobs.length) {
                list.innerHTML = '<li class="text-muted small">暂无拆解任务，<a href="/viral-ref">去拆解</a></li>';
                return;
            }
            list.innerHTML = jobs.slice(0, 5).map((job, idx) => {
                const title = escapeHtml(job.title || '未命名');
                const kind = job.source_kind === 'script' ? '文案' : '视频';
                const meta = `${kind} · ${escapeHtml(statusLabel(job.status))}${job.segment_count ? ` · ${job.segment_count} 段` : ''}`;
                const href = `/viral-ref?job=${encodeURIComponent(job.id)}`;
                return `<li>
                    <span class="hot-rank">${idx + 1}</span>
                    <span><a href="${href}">${title}</a><span class="text-muted small"> · ${meta}</span></span>
                </li>`;
            }).join('');
        } catch (err) {
            list.innerHTML = '<li>拆解任务加载失败</li>';
            console.warn('viral ref recent', err);
        }
    }

    async function loadActivity() {
        const list = document.getElementById('activityList');
        if (!list) return;
        const lines = [];
        try {
            const jobs = await fetchJson('/api/publishing/jobs?limit=5');
            (jobs.items || jobs.jobs || []).slice(0, 3).forEach((job) => {
                lines.push(`发布队列 · ${job.title || job.id || '任务'}`);
            });
        } catch (err) {
            console.warn('activity jobs', err);
        }
        list.innerHTML = lines.length
            ? lines.map((line) => `<li>${line}</li>`).join('')
            : '<li>暂无最近动态</li>';
    }

    async function init() {
        await Promise.all([loadMetrics(), loadHotRadar(), loadViralRefRecent(), loadActivity()]);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
