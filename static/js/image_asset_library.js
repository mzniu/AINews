(function () {
    const PAGE_SIZE = 48;
    const IMAGE_DIMENSION_LABELS = {
        topic_relevance: '主题相关',
        information_value: '信息价值',
        visual_clarity: '画面清晰',
        cover_fit: '封面适配',
        figure_prominence: '人物突出',
        flash_fit: '主画面适配',
        novelty: '新颖度',
    };
    const IMAGE_REASON_LABELS = {
        animated_bonus: '动图加成',
        gif_boost: 'GIF 加成',
        low_resolution: '分辨率偏低',
        tiny_image: '尺寸过小',
        watermark: '水印',
        decorative: '装饰图',
        text_heavy: '文字过多',
        duplicate: '重复图',
    };

    let items = [];
    let page = 0;
    let total = 0;
    let summaryCache = null;
    let searchTimer = null;

    function $(id) {
        return document.getElementById(id);
    }

    function escapeHtml(text) {
        return String(text ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/"/g, '&quot;');
    }

    function gradeBadgeClass(grade) {
        const g = String(grade || '').toUpperCase();
        if (g === 'A') return 'badge-success';
        if (g === 'B') return 'badge-primary';
        if (g === 'C') return 'badge-warning';
        if (g === 'D') return 'badge-secondary';
        return 'badge-light';
    }

    function formatGradeBadge(grade, score) {
        const g = grade || '?';
        const pts = score != null ? ` ${Math.round(Number(score))}` : '';
        return `<span class="badge ${gradeBadgeClass(g)}">${escapeHtml(g)}${pts}</span>`;
    }

    function formatDimScore(value) {
        if (value == null || value === '') return '—';
        const n = Number(value);
        return Number.isFinite(n) ? (Number.isInteger(n) ? String(n) : n.toFixed(1)) : String(value);
    }

    function renderEvalBody(img) {
        const breakdown = img.score_breakdown || {};
        const dims = breakdown.dimensions || {};
        const dimRows = Object.keys(IMAGE_DIMENSION_LABELS).map((key) => {
            const dim = dims[key] || {};
            const score = dim.score != null ? dim.score : img[`${key}_score`];
            const signals = Array.isArray(dim.signals) ? dim.signals.filter(Boolean).join('、') : '';
            return `<li><span>${escapeHtml(IMAGE_DIMENSION_LABELS[key])}</span><strong>${formatDimScore(score)}</strong>${signals ? `<p>${escapeHtml(signals)}</p>` : ''}</li>`;
        }).join('');
        const adjustments = []
            .concat(breakdown.bonuses || [])
            .concat(breakdown.penalties || []);
        const adjRows = adjustments.map((item) => {
            const pts = Number(item.points || 0);
            const sign = pts >= 0 ? '+' : '';
            const label = IMAGE_REASON_LABELS[item.reason] || item.reason || '调整';
            return `<li class="${pts >= 0 ? 'bonus' : 'penalty'}"><span>${escapeHtml(label)}</span><strong>${sign}${formatDimScore(pts)}</strong></li>`;
        }).join('');
        const size = (img.width && img.height)
            ? `${img.width} × ${img.height}`
            : (breakdown.width && breakdown.height ? `${breakdown.width} × ${breakdown.height}` : '');
        const flags = [
            img.is_animated ? '动图' : '',
            img.orientation === 'landscape' ? '横图' : (img.orientation === 'portrait' ? '竖图' : ''),
            size,
        ].filter(Boolean).join(' · ');
        const hasScore = img.relevance_grade || img.relevance_score != null;
        return `
            <div class="image-preview-score-head">
                ${hasScore ? formatGradeBadge(img.relevance_grade, img.relevance_score) : '<span class="badge badge-light">未评估</span>'}
                ${img.relevance_rank ? `<span class="small text-muted">相关度排名 ${img.relevance_rank}</span>` : ''}
            </div>
            ${flags ? `<p class="image-preview-flags">${escapeHtml(flags)}</p>` : ''}
            ${img.verdict ? `<p class="image-preview-verdict">${escapeHtml(img.verdict)}</p>` : ''}
            ${img.content_description || img.caption ? `<p class="image-preview-desc">${escapeHtml(img.content_description || img.caption)}</p>` : ''}
            ${hasScore ? `<h4>维度得分</h4><ul class="image-preview-dims">${dimRows}</ul>` : ''}
            ${adjRows ? `<h4>加减分</h4><ul class="image-preview-dims">${adjRows}</ul>` : ''}
        `;
    }

    function closePreview() {
        const modal = $('imagePreviewModal');
        if (!modal) return;
        modal.hidden = true;
        const photo = $('imagePreviewPhoto');
        if (photo) photo.removeAttribute('src');
    }

    function openPreview(index) {
        const img = items[Number(index)];
        const modal = $('imagePreviewModal');
        if (!img || !modal) return;
        const photo = $('imagePreviewPhoto');
        if (photo) {
            photo.src = img.local_path || '';
            photo.alt = img.content_description || img.caption || '配图大图';
        }
        const articleEl = $('imagePreviewArticle');
        if (articleEl) {
            const href = `/ingestion-library?article_id=${encodeURIComponent(img.article_id)}`;
            articleEl.innerHTML = `<a href="${href}">${escapeHtml(img.article_title || img.article_id)}</a>`;
        }
        const body = $('imagePreviewBody');
        if (body) body.innerHTML = renderEvalBody(img);
        modal.hidden = false;
    }

    function bindPreview() {
        document.querySelectorAll('[data-close-image-preview]').forEach((el) => {
            el.addEventListener('click', closePreview);
        });
        document.addEventListener('keydown', (event) => {
            if (event.key === 'Escape') closePreview();
        });
    }

    function renderSummary(summary) {
        if (!summary) return;
        summaryCache = summary;
        const by = summary.by_grade || {};
        $('statTotal').textContent = String(summary.total_evaluated ?? '—');
        $('statArticles').textContent = String(summary.articles_with_evals ?? '—');
        $('statGradeA').textContent = String(by.A ?? 0);
        $('statGradeB').textContent = String(by.B ?? 0);
        $('statGradeC').textContent = String(by.C ?? 0);
        $('statGradeD').textContent = String(by.D ?? 0);
    }

    async function loadSummaryOnly() {
        try {
            const res = await fetch('/api/ingestion/image-assets/summary');
            if (!res.ok) return;
            const data = await res.json();
            renderSummary(data.summary);
        } catch (err) {
            console.warn(err);
        }
    }

    function renderCard(item, index) {
        const desc = item.content_description || item.caption || item.verdict || '无描述';
        const thumb = item.local_path
            ? `<img src="${escapeHtml(item.local_path)}" alt="" loading="lazy">`
            : '<div class="image-asset-thumb-placeholder">无本地预览</div>';
        const flash = item.flash_fit_score != null
            ? `<span class="badge badge-primary" title="主画面">主 ${Math.round(item.flash_fit_score)}</span>`
            : '';
        const animated = item.is_animated ? '<span class="badge badge-warning">动图</span>' : '';
        return `<button type="button" class="image-asset-card" role="listitem" data-index="${index}">
            <div class="image-asset-thumb-wrap">
                ${thumb}
                <div class="image-asset-badges">
                    ${formatGradeBadge(item.relevance_grade, item.relevance_score)}
                    ${flash}
                    ${animated}
                </div>
            </div>
            <div class="image-asset-body">
                <p class="image-asset-desc">${escapeHtml(desc)}</p>
                <p class="image-asset-title" title="${escapeHtml(item.article_title)}">${escapeHtml(item.article_title)}</p>
            </div>
        </button>`;
    }

    function renderGrid() {
        const grid = $('assetGrid');
        if (!grid) return;
        if (!items.length) {
            grid.innerHTML = '<div class="image-asset-empty">没有匹配的配图。试试放宽筛选，或在资讯库对文章执行「评估配图」。</div>';
            return;
        }
        grid.innerHTML = items.map((item, i) => renderCard(item, i)).join('');
        grid.querySelectorAll('.image-asset-card').forEach((card) => {
            card.addEventListener('click', () => openPreview(card.dataset.index));
        });
    }

    function updatePagination() {
        const maxPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);
        $('prevPageBtn').disabled = page <= 0;
        $('nextPageBtn').disabled = page >= maxPage;
        $('pageLabel').textContent = total
            ? `第 ${page + 1} / ${maxPage + 1} 页（共 ${total} 条）`
            : '无结果';
        const start = total ? page * PAGE_SIZE + 1 : 0;
        const end = Math.min(total, (page + 1) * PAGE_SIZE);
        $('resultHint').textContent = total
            ? `显示 ${start}–${end}，共 ${total} 条${summaryCache ? ` · 库内已评估 ${summaryCache.total_evaluated} 张` : ''}`
            : '';
    }

    function queryParams() {
        const q = ($('searchInput').value || '').trim();
        const grade = $('gradeFilter').value;
        const minScoreRaw = ($('minScoreFilter').value || '').trim();
        const sort = $('sortSelect').value || 'score_desc';
        const params = new URLSearchParams();
        params.set('limit', String(PAGE_SIZE));
        params.set('offset', String(page * PAGE_SIZE));
        params.set('sort', sort);
        if (q) params.set('q', q);
        if (grade) params.set('grade', grade);
        if (minScoreRaw !== '') params.set('min_score', minScoreRaw);
        return params;
    }

    async function loadAssets() {
        const grid = $('assetGrid');
        if (grid) grid.innerHTML = '<div class="image-asset-empty">加载中…</div>';
        try {
            const res = await fetch(`/api/ingestion/image-assets?${queryParams().toString()}`);
            if (!res.ok) throw new Error(`HTTP ${res.status}`);
            const data = await res.json();
            items = data.items || [];
            total = data.total || 0;
            if (data.summary && Object.keys(data.summary).length) {
                renderSummary(data.summary);
            } else if (page === 0 && summaryCache) {
                /* keep header stats */
            } else if (!summaryCache) {
                await loadSummaryOnly();
            }
            renderGrid();
            updatePagination();
        } catch (err) {
            console.error(err);
            if (grid) grid.innerHTML = '<div class="image-asset-empty">加载失败，请稍后重试。</div>';
        }
    }

    function scheduleSearch() {
        if (searchTimer) clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
            page = 0;
            loadAssets();
        }, 320);
    }

    function bindFilters() {
        $('searchInput').addEventListener('input', scheduleSearch);
        ['gradeFilter', 'sortSelect'].forEach((id) => {
            $(id).addEventListener('change', () => {
                page = 0;
                loadAssets();
            });
        });
        $('minScoreFilter').addEventListener('change', () => {
            page = 0;
            loadAssets();
        });
        $('refreshBtn').addEventListener('click', () => {
            summaryCache = null;
            loadAssets();
        });
        $('prevPageBtn').addEventListener('click', () => {
            if (page > 0) {
                page -= 1;
                loadAssets();
            }
        });
        $('nextPageBtn').addEventListener('click', () => {
            const maxPage = Math.max(0, Math.ceil(total / PAGE_SIZE) - 1);
            if (page < maxPage) {
                page += 1;
                loadAssets();
            }
        });
    }

    function init() {
        bindPreview();
        bindFilters();
        loadAssets();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
