(function () {
    let selectedArticleId = null;
    let selectedPrepare = null;
    let sourcesCache = [];
    let sourceNameMap = {};
    let viewMode = 'list';
    const expandedStories = new Set();
    const storyCache = {};
    let storiesData = [];
    let storyTotal = 0;
    let storyOffset = 0;
    const STORY_PAGE = 50;
    let articlesData = [];
    let articleTotal = 0;
    let articleOffset = 0;
    const ARTICLE_PAGE = 50;
    let detailImageCache = [];
    let previewImageIndex = null;
    let previewWatermarkPending = null;
    let hotRadarHighlightId = null;
    let lastStoryCorrectionId = null;

    const IMAGE_DIMENSION_LABELS = {
        topic_relevance: '主题相关度',
        info_value: '信息价值',
        visual_quality: '画质可用性',
        flash_fit: '短视频主画面',
        cover_fit: '封面适配度',
        figure_prominence: '人物突出度',
        compliance: '合规安全',
    };
    const IMAGE_REASON_LABELS = {
        watermark: '水印/二维码',
        logo_only: '纯 logo',
        ad_banner: '广告横幅',
        off_topic: '与主题无关',
        duplicate: '近重复图',
        extreme_aspect: '极端比例',
        portrait: '竖图',
        chapter_title: '章节标题图',
        transition_decor: '过渡装饰图',
        landscape: '横图',
        animated: '动图',
    };
    const POSTER_EDITORIAL_ANGLE_LABELS = {
        technical_result: '技术结果',
        product_availability: '产品可用',
        person_opinion: '人物观点',
        practical_tutorial: '实用教程',
        unexpected_event: '反常事件',
    };

    const $ = (id) => document.getElementById(id);

    async function api(path, options = {}) {
        const resp = await fetch(path, {
            headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
            ...options,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
            throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
        }
        return data;
    }

    let retryTemplateChoice = '';
    async function fillRetryTemplateSelect() {
        const select = document.getElementById('retryTemplateSelect');
        if (!select) return;
        try {
            const data = await api('/api/ingestion/render-templates');
            select.innerHTML = '<option value="">成片模板（系统默认）</option>';
            (data.templates || []).forEach((item) => {
                const opt = document.createElement('option');
                opt.value = item.id;
                const mark = item.id === data.default_template_id ? '（默认）' : '';
                opt.textContent = `${item.label || item.id}${mark}`;
                select.appendChild(opt);
            });
            const keep = retryTemplateChoice
                && [...select.options].some((opt) => opt.value === retryTemplateChoice);
            select.value = keep ? retryTemplateChoice : '';
            if (!keep) retryTemplateChoice = '';
            select.onchange = () => {
                retryTemplateChoice = select.value || '';
                updatePosterRerenderLabel();
            };
            updatePosterRerenderLabel();
        } catch (err) {
            console.warn('加载成片模板失败', err);
        }
    }

    function selectedRetryTemplateId() {
        const select = document.getElementById('retryTemplateSelect');
        if (select) return select.value || '';
        return retryTemplateChoice || '';
    }

    function updatePosterRerenderLabel() {
        const button = document.getElementById('rerenderPlaybookBtn');
        if (!button) return;
        const isPosterTemplate = selectedRetryTemplateId() === 'tech_news_poster';
        button.textContent = isPosterTemplate ? '按海报快讯方案重出' : '按当前打法重新出片';
        button.title = isPosterTemplate
            ? '重新生成海报快讯文案并出片'
            : '按当前内容打法重新生成文案并出片';
    }

    function setStatus(text, type = 'muted') {
        const bar = $('statusBar');
        if (!bar) return;
        bar.className = `small mt-2 text-${type === 'error' ? 'danger' : type === 'ok' ? 'success' : 'muted'}`;
        bar.textContent = text;
    }
    window.setStatus = setStatus;

    async function loadSources() {
        sourcesCache = await api('/api/ingestion/sources');
        sourceNameMap = Object.fromEntries(
            sourcesCache.map((s) => [s.id, s.display_name || s.id])
        );
        const sel = $('sourceSelect');
        const prev = sel.value;
        sel.innerHTML = '<option value="">所有数据源</option>' + sourcesCache.map((s) =>
            `<option value="${s.id}">${s.display_name} (${s.enabled ? '启用' : '停用'})</option>`
        ).join('');
        if (prev && [...sel.options].some((o) => o.value === prev)) {
            sel.value = prev;
        }
        updateSourceToolbar();
    }

    function updateSourceToolbar() {
        const sourceId = $('sourceSelect').value;
        const runBtn = $('runSourceBtn');
        if (runBtn) runBtn.disabled = false;
        if (!sourceId) {
            setStatus(`显示全部 ${sourcesCache.length} 个数据源的文章 · 可一键抓取全部已启用源`);
            return;
        }
        const s = sourcesCache.find((x) => x.id === sourceId);
        if (s) {
            setStatus(`调度: ${s.schedule_cron} | 上次运行: ${s.last_run_at ? formatBeijingDateTime(s.last_run_at) : '—'}`);
        }
    }

    function formatViewCount(count) {
        if (count == null || count === '') return '';
        const n = Number(count);
        if (!Number.isFinite(n)) return '';
        if (n >= 10000) return `${(n / 10000).toFixed(1).replace(/\.0$/, '')}万浏览`;
        return `${n.toLocaleString()} 浏览`;
    }

    function formatImageGradeBadge(grade, score) {
        if (!grade) return '';
        const cls = `grade-${String(grade).toLowerCase()}`;
        const label = score != null ? `${grade} ${Math.round(score)}` : grade;
        return `<span class="badge grade-badge ${cls} img-grade-badge" title="配图相关度">${label}</span>`;
    }

    function renderImageGrid(images, { title, emptyText }) {
        if (!images || !images.length) {
            return `<div class="mb-2"><strong>${title}</strong><br><span class="text-muted">${emptyText}</span></div>`;
        }
        const sorted = [...images].sort((a, b) => {
            const ra = a.relevance_rank ?? 9999;
            const rb = b.relevance_rank ?? 9999;
            if (ra !== rb) return ra - rb;
            return (a.sort_order || 0) - (b.sort_order || 0);
        });
        const start = detailImageCache.length;
        detailImageCache.push(...sorted);
        const cards = sorted.map((img, offset) => {
        const index = start + offset;
        const badge = formatImageGradeBadge(img.relevance_grade, img.relevance_score);
        const spreadBits = formatSpreadBadges(img);
        const animated = img.is_animated ? '<span class="badge badge-warning ml-1" title="动图优先">动图</span>' : '';
        const orient = img.orientation === 'landscape' ? '<span class="badge badge-info ml-1">横图</span>' : (img.orientation === 'portrait' ? '<span class="badge badge-secondary ml-1">竖图</span>' : '');
        const tip = img.content_description || img.verdict || img.caption || '点击查看大图';
        const desc = img.content_description || img.caption || '';
        return `<div class="img-score-card img-score-card-clickable mr-2 mb-2" role="button" tabindex="0"
                    data-image-index="${index}" title="${escapeHtml(tip)}">
                <img src="${img.local_path}" class="thumb" alt="">
                <div class="img-score-badges">${badge}${spreadBits}${animated}${orient}</div>
                ${desc ? `<div class="img-score-desc">${escapeHtml(desc)}</div>` : ''}
            </div>`;
        }).join('');
        return `<div class="mb-2"><strong>${title}</strong><div class="d-flex flex-wrap">${cards}</div></div>`;
    }

    function verdictLabel(verdict) {
        if (verdict === 'readable') return '成片清楚';
        if (verdict === 'fixable') return '能靠裁切';
        if (verdict === 'weak_for_spread') return '不适合硬发';
        return '';
    }

    function formatSpreadBadges(img) {
        const breakdown = img.score_breakdown || img.breakdown || {};
        const isV1 = breakdown.schema === 'spread-eval-v1' || img.spread_score != null || img.frame_verdict;
        if (!isV1) {
            const cover = img.cover_fit_score != null ? `<span class="badge badge-light ml-1" title="封面适配">封面 ${Math.round(img.cover_fit_score)}</span>` : '';
            const flash = img.flash_fit_score != null ? `<span class="badge badge-primary ml-1" title="主画面适配">主画面 ${Math.round(img.flash_fit_score)}</span>` : '';
            const figure = img.figure_prominence_score != null ? `<span class="badge badge-light ml-1" title="人物突出">人物 ${Math.round(img.figure_prominence_score)}</span>` : '';
            return `${flash}${cover}${figure}`;
        }
        const spread = img.spread_score ?? breakdown.spread_score ?? img.relevance_score;
        const verdict = img.frame_verdict || breakdown.frame_verdict;
        const spreadBadge = spread != null ? `<span class="badge badge-primary ml-1" title="9:16 成片传播分">传播 ${Math.round(spread)}</span>` : '';
        const verdictBadge = verdictLabel(verdict) ? `<span class="badge badge-light ml-1">${verdictLabel(verdict)}</span>` : '';
        return `${spreadBadge}${verdictBadge}`;
    }

    function formatDimScore(value) {
        if (value == null || value === '') return '—';
        const n = Number(value);
        return Number.isFinite(n) ? (Number.isInteger(n) ? String(n) : n.toFixed(1)) : String(value);
    }

    function dimScore(dim) {
        if (dim == null || dim === '') return null;
        if (typeof dim === 'number') return dim;
        if (typeof dim === 'object' && dim.score != null && dim.score !== '') return dim.score;
        return null;
    }

    function renderSpreadEvalBody(img, breakdown) {
        const frames = breakdown.frames || {};
        const chronicle = ((frames['9:16'] || {}).chronicle) || {};
        const spread = img.spread_score ?? breakdown.spread_score ?? chronicle.spread_score;
        const message = img.intended_message || breakdown.intended_message || '';
        const note = breakdown.composition_note || '';
        const editorial = breakdown.editorial || {};
        const dims = breakdown.dimensions || {};
        const editRows = ['topic_relevance', 'info_value', 'compliance'].map((key) => {
            const alt = key === 'info_value' ? 'information_value' : key;
            const dim = editorial[key] || editorial[alt] || dims[key] || dims[alt] || {};
            return `<li><span>${escapeHtml({ topic_relevance: '主题', info_value: '信息价值', compliance: '合规' }[key])}</span><strong>${formatDimScore(dimScore(dim))}</strong></li>`;
        }).join('');
        const aspectCards = ['1:1', '4:5', '9:16', '16:9'].map((aspect) => {
            const slots = frames[aspect] || {};
            const slot = aspect === '9:16' ? (slots.chronicle || slots.social || {}) : (slots.social || {});
            const levels = slot.levels || {};
            const bars = ['focus', 'scale', 'safe_zone', 'contrast', 'narrative', 'density'].map((name) => {
                const item = levels[name] || {};
                const weak = item.level === 'weak' ? ' is-weak' : '';
                return `<div class="spread-dim${weak}">${name} ${item.level || '—'}</div>`;
            }).join('');
            return `<div class="spread-aspect-card">
                <strong>${aspect}${aspect === '9:16' ? ' 成片' : ''}</strong>
                <div class="spread-score">${slot.spread_score != null ? slot.spread_score : '—'}</div>
                <div class="small">${escapeHtml(verdictLabel(slot.verdict) || slot.verdict || '')}</div>
                <p class="hint">letterbox/居中示意，非正式裁切</p>
                ${bars}
            </div>`;
        }).join('');
        const imageId = String(img.id || '').trim();
        const idRow = imageId
            ? `<p class="image-preview-id">
                    <span class="image-preview-id-label">配图 ID</span>
                    <code title="配图记录 ID">${escapeHtml(imageId)}</code>
               </p>`
            : '';
        const size = (img.width && img.height)
            ? `${img.width} × ${img.height}`
            : (breakdown.width && breakdown.height ? `${breakdown.width} × ${breakdown.height}` : '');
        const flags = [
            img.is_animated || breakdown.is_animated ? '动图' : '',
            img.orientation === 'landscape' ? '横图' : (img.orientation === 'portrait' ? '竖图' : ''),
            size,
        ].filter(Boolean).join(' · ');
        const desc = img.content_description || img.caption || breakdown.content_description || breakdown.caption || '';
        const verdict = img.verdict || breakdown.verdict || '';
        const dimRows = Object.keys(IMAGE_DIMENSION_LABELS).map((key) => {
            const dim = dims[key] || editorial[key] || {};
            const score = dimScore(dim) != null ? dimScore(dim) : img[`${key}_score`];
            const signals = Array.isArray(dim.signals) ? dim.signals.filter(Boolean).join('、') : '';
            return `<li><span>${escapeHtml(IMAGE_DIMENSION_LABELS[key])}</span><strong>${formatDimScore(score)}</strong>${signals ? `<p>${escapeHtml(signals)}</p>` : ''}</li>`;
        }).join('');
        return `
            ${idRow}
            <div class="image-preview-score-head">
                ${formatImageGradeBadge(img.relevance_grade, img.relevance_score)}
                ${spread != null ? `<span class="badge badge-primary ml-1">传播 ${Math.round(spread)}</span>` : ''}
                ${verdictLabel(img.frame_verdict || breakdown.frame_verdict) ? `<span class="badge badge-light ml-1">${verdictLabel(img.frame_verdict || breakdown.frame_verdict)}</span>` : ''}
            </div>
            ${flags ? `<p class="image-preview-flags">${escapeHtml(flags)}</p>` : ''}
            ${verdict ? `<p class="image-preview-verdict">${escapeHtml(verdict)}</p>` : ''}
            ${desc ? `<p class="image-preview-desc">${escapeHtml(desc)}</p>` : ''}
            ${message ? `<p class="image-preview-verdict">${escapeHtml(message)}</p>` : ''}
            <p class="hint">讯息可编辑与重跑意义层：下期开放</p>
            ${note ? `<p class="image-preview-desc">${escapeHtml(note)}</p>` : ''}
            <h4>选题层</h4><ul class="image-preview-dims">${editRows}</ul>
            <h4>四画幅传播分</h4>
            <div class="spread-aspect-grid">${aspectCards}</div>
            <h4>维度得分</h4><ul class="image-preview-dims">${dimRows}</ul>
        `;
    }

    function renderImageEvalBody(img) {
        if (!img) return '<p class="text-muted">暂无图片</p>';
        const breakdown = img.score_breakdown || img.breakdown || {};
        if (breakdown.schema === 'spread-eval-v1') {
            return renderSpreadEvalBody(img, breakdown);
        }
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
        const bonusReasons = new Set((breakdown.bonuses || []).map((item) => item.reason));
        const adjRows = adjustments.map((item) => {
            const pts = Number(item.points || 0);
            const isBonus = bonusReasons.has(item.reason);
            const signed = isBonus ? pts : -Math.abs(pts);
            const sign = signed >= 0 ? '+' : '';
            const label = IMAGE_REASON_LABELS[item.reason] || item.reason || '调整';
            return `<li class="${isBonus ? 'bonus' : 'penalty'}"><span>${escapeHtml(label)}</span><strong>${sign}${formatDimScore(Math.abs(signed))}</strong></li>`;
        }).join('');
        const size = (img.width && img.height)
            ? `${img.width} × ${img.height}`
            : (breakdown.width && breakdown.height ? `${breakdown.width} × ${breakdown.height}` : '');
        const flags = [
            img.is_animated || breakdown.is_animated ? '动图' : '',
            img.orientation === 'landscape' ? '横图' : (img.orientation === 'portrait' ? '竖图' : ''),
            size,
        ].filter(Boolean).join(' · ');
        const hasScore = img.relevance_grade || img.relevance_score != null;
        return `
            <div class="image-preview-score-head">
                ${hasScore ? formatImageGradeBadge(img.relevance_grade, img.relevance_score) : '<span class="badge badge-light">未评估</span>'}
                ${img.relevance_rank ? `<span class="small text-muted">相关度排名 ${img.relevance_rank}</span>` : ''}
            </div>
            ${flags ? `<p class="image-preview-flags">${escapeHtml(flags)}</p>` : ''}
            ${img.verdict ? `<p class="image-preview-verdict">${escapeHtml(img.verdict)}</p>` : ''}
            ${img.content_description || img.caption ? `<p class="image-preview-desc">${escapeHtml(img.content_description || img.caption)}</p>` : ''}
            ${hasScore ? `<h4>维度得分</h4><ul class="image-preview-dims">${dimRows}</ul>` : '<p class="text-muted">尚未评估配图，可在详情页点击「评估配图」。</p>'}
            ${adjRows ? `<h4>加减分</h4><ul class="image-preview-dims">${adjRows}</ul>` : ''}
        `;
    }

    function normalizeStoragePath(path) {
        return String(path || '').split('?')[0].replace(/^\//, '');
    }

    function urlPathFromStorage(path) {
        const clean = normalizeStoragePath(path);
        if (!clean) return '';
        return clean.startsWith('data/') ? `/${clean}` : clean;
    }

    function resetPreviewWatermarkUi() {
        previewWatermarkPending = null;
        const saveBtn = $('imagePreviewSaveReplaceBtn');
        const removeBtn = $('imagePreviewRemoveWatermarkBtn');
        const installBtn = $('imagePreviewInstallWatermarkBtn');
        if (saveBtn) saveBtn.hidden = true;
        if (installBtn) installBtn.hidden = true;
        if (removeBtn) {
            removeBtn.disabled = false;
            removeBtn.textContent = '去除水印';
        }
        setPreviewWatermarkStatus('');
    }

    function setPreviewWatermarkStatus(text) {
        const el = $('imagePreviewWmStatus');
        if (!el) return;
        el.hidden = !text;
        el.textContent = text || '';
    }

    function closeImagePreview() {
        const modal = $('imagePreviewModal');
        if (!modal) return;
        modal.hidden = true;
        previewImageIndex = null;
        const photo = $('imagePreviewPhoto');
        if (photo) photo.removeAttribute('src');
        resetPreviewWatermarkUi();
    }

    async function deleteImagePreview() {
        const img = previewImageIndex != null ? detailImageCache[previewImageIndex] : null;
        const articleId = selectedArticleId;
        if (!img || !img.id || !articleId) return;
        const label = img.content_description || img.caption || img.original_url || img.id;
        if (!window.confirm(`确定删除这张配图？\n\n${label}\n\n将删除本地文件与数据库记录，且不可恢复。`)) {
            return;
        }
        const btn = $('imagePreviewDeleteBtn');
        if (btn) {
            btn.disabled = true;
            btn.textContent = '删除中…';
        }
        try {
            const res = await api(`/api/ingestion/article-images/${encodeURIComponent(img.id)}`, {
                method: 'DELETE',
            });
            closeImagePreview();
            await selectArticle(articleId);
            setStatus('配图已删除。', 'ok');
        } catch (err) {
            console.warn('deleteImagePreview', err);
            setStatus(`删除配图失败：${err.message || err}`, 'error');
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = '删除配图';
            }
        }
    }

    function openImagePreview(index) {
        const img = detailImageCache[Number(index)];
        const modal = $('imagePreviewModal');
        if (!img || !modal) return;
        previewImageIndex = Number(index);
        const photo = $('imagePreviewPhoto');
        if (photo) {
            photo.src = img.local_path;
            photo.alt = img.content_description || img.caption || '配图大图';
        }
        const body = $('imagePreviewBody');
        if (body) body.innerHTML = renderImageEvalBody(img);
        resetPreviewWatermarkUi();
        modal.hidden = false;
    }

    async function removeWatermarkInPreview() {
        const img = previewImageIndex != null ? detailImageCache[previewImageIndex] : null;
        const removeBtn = $('imagePreviewRemoveWatermarkBtn');
        const installBtn = $('imagePreviewInstallWatermarkBtn');
        if (!img || !img.local_path) {
            setPreviewWatermarkStatus('该配图没有本地文件，无法去除水印。');
            return;
        }
        const apiPath = normalizeStoragePath(img.local_path);
        if (removeBtn) {
            removeBtn.disabled = true;
            removeBtn.textContent = '检测中…';
        }
        if (installBtn) installBtn.hidden = true;
        setPreviewWatermarkStatus('正在检测边角水印…');
        try {
            const detectData = await api('/api/detect-watermark', {
                method: 'POST',
                body: JSON.stringify({ image_path: apiPath, mode: 'smart', corners: 'all' }),
            });
            let regions = detectData.success && detectData.regions ? detectData.regions : [];
            if (!regions.length) {
                setPreviewWatermarkStatus('未检测到水印，尝试擦除右下角…');
                const cornerData = await api('/api/detect-watermark', {
                    method: 'POST',
                    body: JSON.stringify({
                        image_path: apiPath,
                        force_corner: true,
                        corners: 'bottom-right',
                    }),
                });
                regions = cornerData.success && cornerData.regions ? cornerData.regions : [];
            }
            if (!regions.length) {
                setPreviewWatermarkStatus('未找到可去除的水印区域。');
                return;
            }
            if (removeBtn) removeBtn.textContent = '去除中…';
            setPreviewWatermarkStatus(`正在修复 ${regions.length} 个区域…`);
            const removeData = await api('/api/remove-watermark', {
                method: 'POST',
                body: JSON.stringify({ image_path: apiPath, regions }),
            });
            if (!removeData.success || !removeData.cleaned_path) {
                setPreviewWatermarkStatus(removeData.message || '去水印失败');
                if (installBtn && removeData.code === 'lama_unavailable') installBtn.hidden = false;
                return;
            }
            const cleanedUrl = urlPathFromStorage(removeData.cleaned_path);
            previewWatermarkPending = {
                originalPath: apiPath,
                cleanedPath: normalizeStoragePath(removeData.cleaned_path),
            };
            const photo = $('imagePreviewPhoto');
            if (photo) photo.src = `${cleanedUrl}?t=${Date.now()}`;
            const saveBtn = $('imagePreviewSaveReplaceBtn');
            if (saveBtn) saveBtn.hidden = false;
            setPreviewWatermarkStatus('已生成去水印预览。确认后点击「保存并替换原图」。');
        } catch (err) {
            console.warn('removeWatermarkInPreview', err);
            setPreviewWatermarkStatus(`去水印失败：${err.message || err}`);
        } finally {
            if (removeBtn) {
                removeBtn.disabled = false;
                removeBtn.textContent = '去除水印';
            }
        }
    }

    async function installWatermarkRuntime() {
        const installBtn = $('imagePreviewInstallWatermarkBtn');
        if (installBtn) {
            installBtn.disabled = true;
            installBtn.textContent = '安装中…';
        }
        setPreviewWatermarkStatus('正在安装去水印组件并下载模型，首次可能需要几分钟…');
        try {
            const data = await api('/api/watermark-runtime/install', { method: 'POST' });
            setPreviewWatermarkStatus(data.message || (data.success ? '安装完成' : '安装失败'));
            if (data.success && installBtn) installBtn.hidden = true;
        } catch (err) {
            setPreviewWatermarkStatus(err.message || '安装失败');
        } finally {
            if (installBtn) {
                installBtn.disabled = false;
                installBtn.textContent = '安装去水印组件';
            }
        }
    }

    async function savePreviewWatermarkReplace() {
        if (!previewWatermarkPending) {
            setPreviewWatermarkStatus('请先执行「去除水印」。');
            return;
        }
        const saveBtn = $('imagePreviewSaveReplaceBtn');
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.textContent = '保存中…';
        }
        setPreviewWatermarkStatus('正在替换原图…');
        try {
            const result = await api('/api/replace-edited-image', {
                method: 'POST',
                body: JSON.stringify({
                    original_path: previewWatermarkPending.originalPath,
                    new_path: previewWatermarkPending.cleanedPath,
                }),
            });
            if (!result.success) {
                setPreviewWatermarkStatus(result.message || '替换失败');
                return;
            }
            const img = detailImageCache[previewImageIndex];
            const finalUrl = urlPathFromStorage(result.final_path || previewWatermarkPending.originalPath);
            const bust = `${finalUrl}?t=${Date.now()}`;
            if (img) img.local_path = finalUrl;
            const photo = $('imagePreviewPhoto');
            if (photo) photo.src = bust;
            const card = document.querySelector(`.img-score-card-clickable[data-image-index="${previewImageIndex}"] img`);
            if (card) card.src = bust;
            resetPreviewWatermarkUi();
            setPreviewWatermarkStatus('已替换原图。已经出片的视频需要重新出片才会换图。');
        } catch (err) {
            setPreviewWatermarkStatus(err.message || '替换失败');
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.textContent = '保存并替换原图';
            }
        }
    }

    function bindImagePreviewEvents() {
        const detail = $('articleDetail');
        if (detail && !detail.dataset.imagePreviewBound) {
            detail.dataset.imagePreviewBound = '1';
            detail.addEventListener('click', (event) => {
                const card = event.target.closest('.img-score-card-clickable');
                if (!card || !detail.contains(card)) return;
                openImagePreview(card.dataset.imageIndex);
            });
            detail.addEventListener('keydown', (event) => {
                if (event.key !== 'Enter' && event.key !== ' ') return;
                const card = event.target.closest('.img-score-card-clickable');
                if (!card) return;
                event.preventDefault();
                openImagePreview(card.dataset.imageIndex);
            });
        }
        const modal = $('imagePreviewModal');
        if (modal && !modal.dataset.bound) {
            modal.dataset.bound = '1';
            modal.addEventListener('click', (event) => {
                if (event.target.closest('[data-close-image-preview]')) closeImagePreview();
            });
        }
        if (!window.__imagePreviewEscBound) {
            window.__imagePreviewEscBound = true;
            document.addEventListener('keydown', (event) => {
                if (event.key === 'Escape') closeImagePreview();
            });
        }
        const deleteBtn = $('imagePreviewDeleteBtn');
        if (deleteBtn && deleteBtn.dataset.bound !== '1') {
            deleteBtn.dataset.bound = '1';
            deleteBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                deleteImagePreview();
            });
        }
        const removeBtn = $('imagePreviewRemoveWatermarkBtn');
        if (removeBtn && removeBtn.dataset.bound !== '1') {
            removeBtn.dataset.bound = '1';
            removeBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                removeWatermarkInPreview();
            });
        }
        const installBtn = $('imagePreviewInstallWatermarkBtn');
        if (installBtn && installBtn.dataset.bound !== '1') {
            installBtn.dataset.bound = '1';
            installBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                installWatermarkRuntime();
            });
        }
        const saveBtn = $('imagePreviewSaveReplaceBtn');
        if (saveBtn && saveBtn.dataset.bound !== '1') {
            saveBtn.dataset.bound = '1';
            saveBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                savePreviewWatermarkReplace();
            });
        }
    }

    async function runScoreImages(id) {
        setStatus('正在评估配图相关度（视觉模型）…', 'muted');
        try {
            const res = await api(`/api/ingestion/articles/${id}/score-images`, {
                method: 'POST',
                body: JSON.stringify({ force: true, include_story_images: true }),
            });
            const autoN = (res.summary && res.summary.auto_selected_ids) ? res.summary.auto_selected_ids.length : 0;
            setStatus(
                `配图评估完成：${res.scored_count} 张` +
                    (res.from_cache ? '（缓存）' : ` · VL ${res.vl_calls} 次`) +
                    (autoN ? ` · 建议自动勾选 ${autoN} 张` : ''),
                'ok'
            );
            selectArticle(id);
        } catch (e) {
            const msg = e.message || '';
            if (msg.includes('视觉模型')) {
                setStatus(msg + ' — 请先在「模型设置」配置视觉模型', 'error');
            } else {
                setStatus(msg, 'error');
            }
        }
    }

    const PUBLISH_TIER_LABELS = {
        viral_priority: '传播优先',
        standard: '标准队列',
        skip: '建议跳过',
    };

    function getDualScoreInfo(article) {
        const breakdown = article?.score_breakdown || {};
        const final = breakdown.final || {};
        const industry = breakdown.industry || {};
        const viral = breakdown.viral || {};
        const industryGrade = final.industry_grade || breakdown.grade || article?.score_grade;
        const industryTotal = final.industry_total ?? breakdown.total ?? article?.score_total;
        const viralGrade = final.viral_grade || viral.grade || article?.viral_score_grade;
        const viralTotal = final.viral_total ?? viral.total ?? article?.viral_score_total;
        const publishTier = final.publish_tier || article?.publish_tier;
        const hasViral = Boolean(viralGrade || viral.total != null || article?.viral_score_grade);
        return {
            industryGrade,
            industryTotal,
            viralGrade,
            viralTotal,
            publishTier,
            hasViral,
            industry,
            viral,
            final,
            breakdown,
        };
    }

    function formatGradeBadge(grade, total, options = {}) {
        const kind = options.kind || 'industry';
        if (!grade) return '<span class="badge badge-light">未评分</span>';
        const cls = `grade-${String(grade).toLowerCase()}`;
        const scoreNum = total != null && Number.isFinite(Number(total)) ? Math.round(Number(total)) : null;
        const label = scoreNum != null ? `${grade} ${scoreNum}` : grade;
        const kindCls = kind === 'viral' ? ' grade-badge-viral' : ' grade-badge-industry';
        const title = options.title || (kind === 'viral' ? '传播潜力' : '行业质量');
        return `<span class="badge grade-badge${kindCls} ${cls}" title="${escapeHtml(title)}">${escapeHtml(label)}</span>`;
    }

    function formatScoreBadge(grade, total) {
        return formatGradeBadge(grade, total, { kind: 'industry', title: '行业质量' });
    }

    function formatDualScoreBadges(article) {
        const info = getDualScoreInfo(article);
        const parts = [formatGradeBadge(info.industryGrade, info.industryTotal, { kind: 'industry' })];
        if (info.hasViral) {
            parts.push(formatGradeBadge(info.viralGrade, info.viralTotal, { kind: 'viral' }));
        }
        if (article?.editorial_score_total != null) {
            parts.push(`<span class="badge badge-light" title="内容价值">内容 ${escapeHtml(article.editorial_score_total)}</span>`);
        }
        if (info.publishTier) {
            parts.push(formatPublishTierBadge(info.publishTier));
        }
        return parts.join('');
    }

    function formatPublishTierBadge(tier) {
        if (!tier) return '';
        const label = PUBLISH_TIER_LABELS[tier] || tier;
        const cls = `publish-tier-${String(tier).replace(/_/g, '-')}`;
        return `<span class="badge publish-tier-badge ${cls}" title="发布分层（影子模式）">${escapeHtml(label)}</span>`;
    }

    function renderBonusList(items, emptyText) {
        if (!items || !items.length) return `<p class="small text-muted mb-0">${escapeHtml(emptyText)}</p>`;
        return `<ul class="score-bonus-list mb-0 pl-3">${items.map((item) => {
            const pts = Number(item.points);
            const sign = pts > 0 ? '+' : '';
            return `<li class="small">${escapeHtml(item.reason || '')} ${sign}${pts}</li>`;
        }).join('')}</ul>`;
    }

    function renderMotiveList(motives) {
        if (!motives || !motives.length) return '<p class="small text-muted mb-0">暂无动机信号</p>';
        return `<ul class="score-motive-list mb-0 pl-3">${motives.map((motive) => `
            <li class="small">
                <strong>${escapeHtml(motive.label || motive.key || '')}</strong>
                ${motive.score}/10
                ${(motive.signals || []).length ? ` · ${escapeHtml(motive.signals.slice(0, 4).join('、'))}` : ''}
            </li>`).join('')}</ul>`;
    }

    function renderHookGate(hookGate) {
        if (!hookGate) return '';
        const dims = [
            hookGate.subject ? '主体' : null,
            hookGate.number ? '数字' : null,
            hookGate.conflict ? '冲突' : null,
        ].filter(Boolean);
        const status = hookGate.passed ? '已通过' : '未通过';
        return `<p class="small text-muted mb-2">标题钩子检测：${status}${dims.length ? `（${dims.join(' / ')}）` : ''}</p>`;
    }

    function renderScorePanel(article) {
        const breakdown = article.score_breakdown || {};
        const info = getDualScoreInfo(article);
        const industry = info.industry;
        const viral = info.viral;
        const editorial = article.editorial_fit || breakdown.editorial_fit || {};
        const dims = (breakdown.dimensions || industry.dimensions || [])
            .map((d) => `<li class="small">${escapeHtml(d.label)} ${d.score}/10 · ${escapeHtml((d.signals || []).join('、'))}</li>`)
            .join('');
        const industryBonuses = industry.bonuses || breakdown.bonuses || [];
        const industryPenalties = industry.penalties || breakdown.penalties || [];
        const llm = breakdown.llm || {};
        const rule = breakdown.rule || {};
        const final = info.final || {};
        const ruleNote =
            rule.grade && final.grade && rule.grade !== final.grade
                ? `<p class="small text-muted">规则初评 ${rule.grade}（${rule.total}）→ LLM 修正为 ${final.grade}（${final.total}）</p>`
                : '';
        const adjustReason = llm.grade_adjust_reason
            ? `<p class="small text-muted">修正说明：${escapeHtml(llm.grade_adjust_reason)}</p>`
            : '';
        const hotRadar = breakdown.hot_radar;
        const hotRadarBlock = hotRadar ? `
            <div class="score-hot-radar mt-2 small">
                <strong>热榜雷达</strong>
                <p class="mb-1">#${hotRadar.rank} · 热度 ${escapeHtml(hotRadar.heat_label || '—')} · ${escapeHtml(hotRadar.match_method === 'url' ? 'URL' : '标题')}命中</p>
                <p class="text-muted mb-1">${escapeHtml(hotRadar.hot_title || '')}</p>
                <a href="/hot-radar?article_id=${encodeURIComponent(article.id || '')}">查看热榜详情</a>
            </div>` : '';
        const llmBlock = llm.comment ? `
            <div class="score-llm mt-2">
                <strong>AI 评语</strong>
                <p class="small mb-1">${escapeHtml(llm.comment)}</p>
                ${llm.flash_verdict ? `<p class="small text-muted">判断：${escapeHtml(llm.flash_verdict)}</p>` : ''}
                ${llm.headline_angle ? `<p class="small text-muted">角度：${escapeHtml(llm.headline_angle)}</p>` : ''}
                ${llm.why_now ? `<p class="small text-muted">时机：${escapeHtml(llm.why_now)}</p>` : ''}
                ${llm.risks ? `<p class="small text-muted">风险：${escapeHtml(llm.risks)}</p>` : ''}
                ${adjustReason}
            </div>` : (article.score_comment ? `<p class="small">${escapeHtml(article.score_comment)}</p>` : '');
        const industryRecommendation = industry.recommendation || breakdown.recommendation || '';
        const viralRecommendation = viral.recommendation || '';
        const viralBlock = info.hasViral ? `
            <div class="score-dimension-block mt-3">
                <div class="score-dimension-head">
                    <strong>传播潜力</strong>
                    <span class="small text-muted">${escapeHtml(viralRecommendation)}</span>
                </div>
                ${renderMotiveList(viral.motives)}
                ${renderHookGate(viral.hook_gate)}
                ${(viral.platform_fit || []).length ? `<p class="small text-muted mb-2">平台适配：${escapeHtml(viral.platform_fit.join('、'))}</p>` : ''}
                <div class="small mt-2"><strong>传播加成</strong></div>
                ${renderBonusList(viral.bonuses, '无额外传播加成')}
            </div>` : '';
        const editorialDimensions = (editorial.dimensions || [])
            .map((dimension) => `<li class="small">${escapeHtml(dimension.label)} ${escapeHtml(dimension.score)}/10
                ${dimension.signals?.length ? ` · ${escapeHtml(dimension.signals.join('、'))}` : ''}
                ${dimension.excerpt ? `<div class="text-muted">${escapeHtml(dimension.excerpt)}</div>` : ''}
            </li>`)
            .join('');
        const editorialRisks = (editorial.verification_risks || [])
            .map((risk) => `<li class="small text-warning">${escapeHtml(risk)}</li>`)
            .join('');
        const editorialBlock = editorial.schema === 'editorial-fit-v1' ? `
            <div class="score-dimension-block mt-3">
                <div class="score-dimension-head">
                    <strong>内容价值 ${escapeHtml(editorial.score)}/100</strong>
                    <span class="small text-muted">${escapeHtml(editorial.angle_label || '素材看点不足')}${editorial.confidence === 'low' ? ' · 仅有标题线索' : ''}</span>
                </div>
                <ul class="mb-1 pl-3">${editorialDimensions}</ul>
                ${editorialRisks ? `<div class="small mt-2"><strong>核实提醒</strong><ul class="mb-1 pl-3">${editorialRisks}</ul></div>` : ''}
            </div>` : '';
        const penaltyBlock = industryPenalties.length
            ? `<div class="small mt-2 text-warning"><strong>扣分</strong>${renderBonusList(industryPenalties, '')}</div>`
            : '';
        if (!article.score_breakdown) {
            return editorialBlock || '<p class="text-muted small">暂无评分，可点击下方按钮生成。</p>';
        }
        return `
            <div class="score-panel mb-3">
                <div class="score-dual-summary mb-3">
                    <div class="score-dual-badges">
                        ${formatDualScoreBadges(article)}
                    </div>
                    <p class="small text-muted mb-0 mt-2">
                        行业 ${info.industryTotal != null ? Math.round(info.industryTotal) : '—'} 分
                        ${info.hasViral ? ` · 传播 ${info.viralTotal != null ? Math.round(info.viralTotal) : '—'} 分` : ''}
                        ${info.publishTier ? ` · ${escapeHtml(PUBLISH_TIER_LABELS[info.publishTier] || info.publishTier)}` : ''}
                    </p>
                </div>
                <div class="score-dimension-block">
                    <div class="score-dimension-head">
                        <strong>行业质量</strong>
                        <span class="small text-muted">${escapeHtml(industryRecommendation)}</span>
                    </div>
                    ${ruleNote}
                    <ul class="mb-1 pl-3">${dims}</ul>
                    ${industryBonuses.length ? `<div class="small mt-2"><strong>行业加成</strong>${renderBonusList(industryBonuses, '')}</div>` : ''}
                    ${penaltyBlock}
                </div>
                ${viralBlock}
                ${editorialBlock}
                ${hotRadarBlock}
                ${llmBlock}
            </div>`;
    }

    function setListPanelTitle(text, countLabel) {
        const titleEl = $('listPanelTitleText');
        const countEl = $('articleCount');
        if (titleEl) titleEl.textContent = text;
        if (countEl) countEl.textContent = countLabel;
    }

    function refreshMainList() {
        if (viewMode === 'tree') {
            return loadStories(false);
        }
        return loadArticles();
    }

    function setViewMode(mode) {
        viewMode = mode === 'tree' ? 'tree' : 'list';
        $('viewListBtn')?.classList.toggle('active', viewMode === 'list');
        $('viewTreeBtn')?.classList.toggle('active', viewMode === 'tree');
        const treeFilter = $('treeFilterWrap');
        if (treeFilter) treeFilter.style.display = viewMode === 'tree' ? '' : 'none';
        const aiBtn = $('aiReviewBtn');
        if (aiBtn) aiBtn.style.display = viewMode === 'tree' ? '' : 'none';
        const undoCorrectionBtn = $('undoStoryCorrectionBtn');
        if (undoCorrectionBtn && viewMode !== 'tree') undoCorrectionBtn.style.display = 'none';
        const aiPanel = $('aiReviewPanel');
        if (aiPanel && viewMode !== 'tree') aiPanel.style.display = 'none';
        const sortSel = $('sortSelect');
        if (sortSel) sortSel.disabled = viewMode === 'tree';
        refreshMainList().catch((e) => setStatus(e.message, 'error'));
    }

    function getFilteredStories() {
        const q = ($('searchInput')?.value || '').trim().toLowerCase();
        const multiOnly = $('treeMultiOnly')?.checked !== false;
        return storiesData.filter((story) => {
            if (multiOnly && (story.article_count || 0) < 2) return false;
            if (q && !(story.canonical_title || '').toLowerCase().includes(q)) return false;
            return true;
        });
    }

    function sortStoryArticles(articles, primaryId) {
        return [...articles].sort((a, b) => {
            const aPrimary = a.id === primaryId || a.role === 'primary';
            const bPrimary = b.id === primaryId || b.role === 'primary';
            if (aPrimary !== bPrimary) return aPrimary ? -1 : 1;
            return (b.score_total || 0) - (a.score_total || 0);
        });
    }

    function renderPrimaryArticleButton(articleId, primaryId) {
        if (!primaryId || primaryId === articleId) return '';
        return `<button type="button" class="btn btn-sm btn-outline-primary open-primary-btn"
            data-primary-id="${escapeHtml(primaryId)}" title="打开同题代表篇（用于发布出片）">代表篇</button>`;
    }

    function renderRecrawlArticleButton(articleId) {
        return `<button type="button" class="btn btn-sm btn-outline-secondary recrawl-article-btn"
            data-article-id="${escapeHtml(articleId)}" title="重新抓取正文与配图">重新抓取</button>`;
    }

    function wireRecrawlArticleButtons(root) {
        const scope = root || document;
        scope.querySelectorAll('.recrawl-article-btn').forEach((btn) => {
            btn.addEventListener('click', (event) => {
                event.stopPropagation();
                recrawlArticle(btn.dataset.articleId, btn);
            });
        });
    }

    async function recrawlArticle(id, button) {
        if (!id) return;
        if (button) button.disabled = true;
        try {
            const res = await api(`/api/ingestion/articles/${id}/recrawl`, { method: 'POST' });
            setStatus(res.message || '已提交重新抓取', 'ok');
            if (selectedArticleId === id) {
                await selectArticle(id);
            }
            await refreshMainList();
        } catch (err) {
            setStatus(err.message, 'error');
        } finally {
            if (button) button.disabled = false;
        }
    }

    function wirePrimaryArticleButtons(root) {
        const scope = root || document;
        scope.querySelectorAll('.open-primary-btn').forEach((btn) => {
            btn.addEventListener('click', (event) => {
                event.stopPropagation();
                const primaryId = btn.dataset.primaryId;
                if (primaryId) selectArticle(primaryId);
            });
        });
    }

    function renderTreeArticleRow(article, story) {
        const isPrimary = article.id === story.primary_article_id || article.role === 'primary';
        const thumbSrc = coverMediaUrl(article);
        const thumb = thumbSrc
            ? `<img class="thumb" src="${thumbSrc}" alt="">`
            : '<div class="thumb thumb-placeholder"></div>';
        const pub = article.published_at ? formatBeijingDateTime(article.published_at) : '—';
        const views = formatViewCount(article.view_count);
        const roleBadge = isPrimary
            ? '<span class="badge badge-success ml-1">代表篇</span>'
            : `<span class="badge badge-light ml-1">${escapeHtml(article.role || 'related')}</span>`;
        const sim = article.similarity_score != null
            ? `<span class="badge badge-secondary ml-1" title="聚类相似度">${Math.round(article.similarity_score * 100)}%</span>`
            : '';
        const videoBadge = article.has_generated_video
            ? '<span class="badge badge-primary ml-1">已出片</span>'
            : (article.media_pipeline_status === 'running' || article.media_pipeline_status === 'pending'
                ? '<span class="badge badge-warning ml-1">出片中</span>' : '');
        const publishedBadge = article.has_published
            ? '<span class="badge badge-published ml-1" title="已发布到平台">已发布</span>'
            : '';
        const primaryBtn = renderPrimaryArticleButton(article.id, story.primary_article_id);
        const recrawlBtn = renderRecrawlArticleButton(article.id);
        const storyArticleIds = (storyCache[story.id] || []).map((member) => member.id);
        const splitBtn = storyArticleIds.length > 1
            ? `<button type="button" class="btn btn-xs btn-outline-secondary split-story-article-btn"
                data-story-id="${escapeHtml(story.id)}"
                data-article-id="${escapeHtml(article.id)}"
                data-expected-article-ids="${escapeHtml(JSON.stringify(storyArticleIds))}"
                title="将这篇文章移出当前 Story">移出同题</button>`
            : '';
        return `
            <div class="story-tree-article ${selectedArticleId === article.id ? 'selected' : ''} ${isPrimary ? 'is-primary' : ''}"
                 data-id="${article.id}">
                ${thumb}
                <div class="flex-grow-1">
                    <div class="font-weight-bold">${escapeHtml(article.title)}</div>
                    ${renderArticleIdLine(article.id, 'article-list-id')}
                    <div class="small text-muted">
                        ${escapeHtml(sourceNameMap[article.source_id] || article.source_id)}
                        · ${pub}${views ? ` · ${views}` : ''} · 图 ${article.image_count || 0}
                    </div>
                    <div class="article-item-actions mt-1">
                        ${formatDualScoreBadges(article)}${roleBadge}${sim}${videoBadge}${publishedBadge}${recrawlBtn}${primaryBtn}${splitBtn}
                    </div>
                </div>
            </div>`;
    }

    function renderStoryChildren(story) {
        const articles = storyCache[story.id];
        if (!articles) {
            return '<div class="story-loading small text-muted">加载成员文章…</div>';
        }
        if (!articles.length) {
            return '<div class="story-loading small text-muted">暂无成员文章</div>';
        }
        return sortStoryArticles(articles, story.primary_article_id)
            .map((article) => renderTreeArticleRow(article, story))
            .join('');
    }

    function wireStoryTreeEvents() {
        const list = $('articleList');
        if (!list) return;
        list.querySelectorAll('.story-tree-header').forEach((el) => {
            el.addEventListener('click', (e) => {
                e.stopPropagation();
                toggleStory(el.dataset.storyId).catch((err) => setStatus(err.message, 'error'));
            });
        });
        list.querySelectorAll('.story-tree-article').forEach((el) => {
            el.addEventListener('click', (e) => {
                if (e.target.closest('.open-primary-btn, .recrawl-article-btn, .copy-article-id-btn, .split-story-article-btn, a')) return;
                e.stopPropagation();
                selectArticle(el.dataset.id);
            });
        });
        wirePrimaryArticleButtons(list);
        wireRecrawlArticleButtons(list);
        wireStorySplitButtons(list);
        wireArticleIdCopyButtons(list);
        wirePremiumVideoButtons(list);
    }

    async function toggleStory(storyId) {
        if (!storyId) return;
        if (expandedStories.has(storyId)) {
            expandedStories.delete(storyId);
        } else {
            expandedStories.add(storyId);
            if (!storyCache[storyId]) {
                const data = await api(`/api/ingestion/stories/${storyId}/articles`);
                storyCache[storyId] = data.articles || [];
            }
        }
        renderStoryTree();
    }

    function wireStorySplitButtons(container) {
        container.querySelectorAll('.split-story-article-btn').forEach((button) => {
            button.addEventListener('click', (event) => {
                event.stopPropagation();
                let expectedArticleIds = [];
                try {
                    expectedArticleIds = JSON.parse(button.dataset.expectedArticleIds || '[]');
                } catch (_) {
                    setStatus('成员快照无效，请刷新 Story 后重试', 'error');
                    return;
                }
                if (!window.confirm('将这篇文章移出当前 Story，并单独建立一个 Story？')) return;
                applyStoryArticleSplit(
                    button.dataset.storyId,
                    button.dataset.articleId,
                    expectedArticleIds,
                    button,
                ).catch((err) => setStatus(err.message, 'error'));
            });
        });
    }

    async function applyStoryArticleSplit(storyId, articleId, expectedArticleIds, button) {
        if (!storyId || !articleId || !Array.isArray(expectedArticleIds) || !expectedArticleIds.includes(articleId)) {
            throw new Error('拆分数据无效，请刷新后重试');
        }
        if (button) button.disabled = true;
        setStatus('正在拆分 Story…', 'muted');
        try {
            const result = await api(
                `/api/ingestion/stories/${encodeURIComponent(storyId)}/split`,
                {
                    method: 'POST',
                    body: JSON.stringify({ article_id: articleId, expected_article_ids: expectedArticleIds }),
                }
            );
            lastStoryCorrectionId = result.correction_id;
            Object.keys(storyCache).forEach((key) => delete storyCache[key]);
            await refreshMainList();
            setStatus('已拆分 Story，可以从工具栏撤销', 'ok');
        } finally {
            if (button) button.disabled = false;
        }
    }

    function renderStoryTree() {
        const list = $('articleList');
        const loadMore = $('storyLoadMore');
        const filtered = getFilteredStories();
        setListPanelTitle('同题聚类', `${filtered.length}/${storyTotal}`);

        if (!filtered.length) {
            list.innerHTML = '<p class="text-muted">暂无符合条件的 Story 聚类。可取消「仅多篇同题」或调整搜索词。</p>';
            if (loadMore) loadMore.style.display = 'none';
            return;
        }

        list.innerHTML = filtered.map((story) => {
            const expanded = expandedStories.has(story.id);
            const chevron = expanded ? '▼' : '▶';
            const multiBadge = (story.article_count || 0) > 1
                ? `<span class="badge badge-info">${story.article_count} 篇</span>`
                : `<span class="badge badge-light">${story.article_count || 1} 篇</span>`;
            const method = story.cluster_method ? `<span class="badge badge-secondary ml-1">${escapeHtml(story.cluster_method)}</span>` : '';
            const updated = story.updated_at ? formatBeijingDateTime(story.updated_at) : '—';
            return `
                <div class="story-tree-node" data-story-id="${story.id}">
                    <div class="story-tree-header ${expanded ? 'expanded' : ''}" data-story-id="${story.id}">
                        <span class="story-chevron" aria-hidden="true">${chevron}</span>
                        <div class="flex-grow-1">
                            <div class="font-weight-bold">${escapeHtml(story.canonical_title)}</div>
                            <div class="small text-muted">更新 ${updated}${story.cluster_score != null ? ` · 相似度 ${Math.round(story.cluster_score * 100)}%` : ''}</div>
                            <div class="mt-1">${multiBadge}${method}</div>
                        </div>
                    </div>
                    ${expanded ? `<div class="story-tree-children">${renderStoryChildren(story)}</div>` : ''}
                </div>`;
        }).join('');

        wireStoryTreeEvents();
        if (loadMore) {
            loadMore.style.display = storyOffset < storyTotal ? 'block' : 'none';
        }
        const articleLoadMore = $('articleLoadMore');
        if (articleLoadMore) articleLoadMore.style.display = 'none';
    }

    async function loadStories(append = false) {
        if (!append) {
            storyOffset = 0;
            storiesData = [];
        }
        const data = await api(`/api/ingestion/stories?limit=${STORY_PAGE}&offset=${storyOffset}`);
        const batch = data.stories || [];
        storiesData = append ? storiesData.concat(batch) : batch;
        storyTotal = data.total || storiesData.length;
        storyOffset = storiesData.length;
        renderStoryTree();
        await refreshStoryCorrectionUndoButton();
    }

    function renderAiReviewPanel(data) {
        const panel = $('aiReviewPanel');
        const content = $('aiReviewContent');
        if (!panel || !content) return;
        panel.style.display = 'block';

        if (data.skipped) {
            content.innerHTML = `<p>巡检已跳过：${escapeHtml(data.reason || 'disabled')}</p>`;
            return;
        }

        const mergeItems = (data.merge_suggestions || []).map((item) => `
            <div class="ai-suggestion">
                <div><strong>建议合并 Story</strong> · 置信度 ${Math.round((item.confidence || 0) * 100)}%</div>
                <div class="mt-1">${escapeHtml(item.title_a || '')}</div>
                <div class="text-muted">↕</div>
                <div>${escapeHtml(item.title_b || '')}</div>
                <div class="small text-muted mt-1">${escapeHtml(item.reason || '')}</div>
                <div class="ai-suggestion-actions">
                    <button type="button" class="btn btn-sm btn-primary apply-merge-btn"
                        data-article-ids='${JSON.stringify(item.article_ids || [])}'>应用合并</button>
                </div>
            </div>
        `).join('');

        const splitItems = (data.split_suggestions || []).map((item) => `
            <div class="ai-suggestion">
                <div><strong>建议移出 Story</strong> · 文章 ${escapeHtml(item.article_id || '')}</div>
                <div class="small text-muted mt-1">${escapeHtml(item.reason || '')}</div>
                <div class="ai-suggestion-actions">
                    <button type="button" class="btn btn-sm btn-primary apply-split-btn"
                        data-story-id="${escapeHtml(item.story_id || '')}"
                        data-article-id="${escapeHtml(item.article_id || '')}"
                        data-expected-article-ids="${escapeHtml(JSON.stringify(item.expected_article_ids || []))}">应用拆分</button>
                </div>
            </div>
        `).join('');

        const incoherent = (data.story_reviews || []).filter((row) => row.review && row.review.coherent === false);
        const incoherentItems = incoherent.map((row) => `
            <div class="ai-suggestion">
                <div><strong>聚类可能不合理</strong> · Story ${escapeHtml(row.story_id || '')}</div>
                <div class="small text-muted mt-1">${escapeHtml((row.review && row.review.summary) || row.review?.reason || '')}</div>
            </div>
        `).join('');

        content.innerHTML = `
            <p class="mb-2">已巡检 ${data.reviewed_stories || 0} 个 Story，发现 ${data.incoherent_stories || 0} 个可能不合理聚类，${(data.merge_suggestions || []).length} 条合并建议。</p>
            ${mergeItems ? `<div class="ai-review-section"><h4>合并建议</h4>${mergeItems}</div>` : ''}
            ${splitItems ? `<div class="ai-review-section"><h4>拆分建议</h4>${splitItems}</div>` : ''}
            ${incoherentItems ? `<div class="ai-review-section"><h4>不一致 Story</h4>${incoherentItems}</div>` : ''}
            ${!mergeItems && !splitItems && !incoherentItems ? '<p class="text-success">未发现需要处理的聚类问题。</p>' : ''}
        `;

        content.querySelectorAll('.apply-split-btn').forEach((btn) => {
            btn.addEventListener('click', async () => {
                let expectedArticleIds = [];
                try {
                    expectedArticleIds = JSON.parse(btn.dataset.expectedArticleIds || '[]');
                } catch (_) {
                    setStatus('拆分快照无效，请重新运行巡检', 'error');
                    return;
                }
                if (!Array.isArray(expectedArticleIds) || !expectedArticleIds.includes(btn.dataset.articleId)) {
                    setStatus('拆分数据无效，请重新运行巡检', 'error');
                    return;
                }
                try {
                    await applyStoryArticleSplit(
                        btn.dataset.storyId,
                        btn.dataset.articleId,
                        expectedArticleIds,
                        btn,
                    );
                } catch (err) {
                    setStatus(err.message, 'error');
                }
            });
        });

        content.querySelectorAll('.apply-merge-btn').forEach((btn) => {
            btn.addEventListener('click', async () => {
                let articleIds = [];
                try {
                    articleIds = JSON.parse(btn.dataset.articleIds || '[]');
                } catch (_) {
                    setStatus('合并数据无效', 'error');
                    return;
                }
                if (!Array.isArray(articleIds) || articleIds.length < 2) {
                    setStatus('合并至少需要 2 篇文章', 'error');
                    return;
                }
                setStatus('正在应用 AI 合并建议…', 'muted');
                try {
                    const result = await api('/api/ingestion/stories/merge', {
                        method: 'POST',
                        body: JSON.stringify({ article_ids: articleIds }),
                    });
                    lastStoryCorrectionId = result.correction_id;
                    Object.keys(storyCache).forEach((key) => delete storyCache[key]);
                    await refreshMainList();
                    setStatus('已应用合并建议，可以撤销这次操作', 'ok');
                } catch (err) {
                    setStatus(err.message, 'error');
                }
            });
        });
    }

    async function refreshStoryCorrectionUndoButton() {
        const button = $('undoStoryCorrectionBtn');
        if (!button) return;
        try {
            const data = await api('/api/ingestion/stories/corrections/latest');
            const correction = data.correction;
            lastStoryCorrectionId = correction?.id || null;
            button.style.display = viewMode === 'tree' && lastStoryCorrectionId ? '' : 'none';
            button.textContent = correction?.action === 'split' ? '撤销拆分' : '撤销合并';
            button.onclick = async () => {
                if (!lastStoryCorrectionId) return;
                button.disabled = true;
                try {
                    await api(
                        `/api/ingestion/stories/corrections/${encodeURIComponent(lastStoryCorrectionId)}/undo`,
                        { method: 'POST' }
                    );
                    Object.keys(storyCache).forEach((key) => delete storyCache[key]);
                    await refreshMainList();
                    setStatus('已撤销最近一次同题纠错', 'ok');
                } catch (err) {
                    setStatus(err.message, 'error');
                } finally {
                    button.disabled = false;
                    await refreshStoryCorrectionUndoButton();
                }
            };
        } catch (err) {
            button.style.display = 'none';
            console.warn('加载最近一次同题纠错失败', err);
        }
    }

    async function runAiReview() {
        setStatus('AI 正在巡检近期 Story 聚类（可能需要数十秒）…', 'muted');
        try {
            const data = await api('/api/ingestion/stories/ai-review?limit=30', { method: 'POST' });
            renderAiReviewPanel(data);
            setStatus(
                `AI 巡检完成：${data.reviewed_stories || 0} 个 Story，${(data.merge_suggestions || []).length} 条合并建议`,
                'ok'
            );
        } catch (err) {
            setStatus(err.message, 'error');
        }
    }

    function articleGradeLetter(article) {
        const breakdown = article?.score_breakdown || {};
        const final = breakdown.final || {};
        const viral = breakdown.viral || {};
        return (
            final.viral_grade
            || viral.grade
            || article?.viral_score_grade
            || final.grade
            || breakdown.grade
            || article?.score_grade
            || ''
        ).toString().trim().charAt(0).toLowerCase();
    }

    function renderArticleGradeBar(article) {
        const grade = articleGradeLetter(article);
        const cls = grade ? `grade-${grade}` : 'grade-c';
        return `<div class="article-grade-bar ${cls}" aria-hidden="true"></div>`;
    }

    function buildArticleItemHtml(a, showSource) {
        const thumbSrc = coverMediaUrl(a);
        const thumb = thumbSrc
            ? `<img class="thumb" src="${thumbSrc}" alt="">`
            : '<div class="thumb thumb-placeholder"></div>';
        const pub = a.published_at ? formatBeijingDateTime(a.published_at) : '—';
        const views = formatViewCount(a.view_count);
        const storyBadge = a.story_id
            ? (a.is_story_primary
                ? `<span class="badge badge-info ml-1" title="同题代表篇">代表篇</span>`
                : `<span class="badge badge-info ml-1" title="同题 story">同题</span>`)
            : '';
        const primaryBtn = renderPrimaryArticleButton(a.id, a.story_primary_article_id);
        const recrawlBtn = renderRecrawlArticleButton(a.id);
        const gradeBadge = formatDualScoreBadges(a);
        const sourceBadge = showSource
            ? `<span class="badge badge-secondary mr-1">${escapeHtml(sourceNameMap[a.source_id] || a.source_id)}</span>`
            : '';
        const prepBadge = a.video_prep_ready
            ? '<span class="badge badge-success ml-1" title="主页素材已就绪">主页就绪</span>'
            : '';
        const videoBadge = a.has_generated_video
            ? '<span class="badge badge-primary ml-1" title="已自动生成视频">已出片</span>'
            : (a.media_pipeline_status === 'running' || a.media_pipeline_status === 'pending'
                ? '<span class="badge badge-warning ml-1">出片中</span>' : '');
        const publishedBadge = a.has_published
            ? '<span class="badge badge-published ml-1" title="已发布到平台">已发布</span>'
            : '';
        const hotHighlight = a.id === hotRadarHighlightId ? ' hot-radar-highlight' : '';
        return `
            <div class="article-item ${selectedArticleId === a.id ? 'selected' : ''}${hotHighlight}"
                 data-id="${a.id}">
                ${renderArticleGradeBar(a)}
                ${thumb}
                <div class="flex-grow-1">
                    <div class="font-weight-bold">${escapeHtml(a.title)}</div>
                    ${renderArticleIdLine(a.id, 'article-list-id')}
                    <div class="small text-muted">${pub}${views ? ` · ${views}` : ''} · ${escapeHtml(a.theme || '')} · 图 ${a.image_count}${a.story_id ? ' · 同题' : ''}</div>
                    <div class="article-item-actions mt-1">
                        ${sourceBadge}${gradeBadge}${prepBadge}${videoBadge}${publishedBadge}
                        <span class="badge badge-${a.status === 'selected' ? 'success' : 'light'}">${a.status}</span>
                        ${storyBadge}${recrawlBtn}${primaryBtn}
                    </div>
                </div>
            </div>`;
    }

    function wireArticleListEvents(list) {
        list.querySelectorAll('.article-item').forEach((el) => {
            el.addEventListener('click', (e) => {
                if (e.target.closest('.open-primary-btn, .recrawl-article-btn, .copy-article-id-btn, a')) return;
                selectArticle(el.dataset.id);
            });
        });
        wirePrimaryArticleButtons(list);
        wireRecrawlArticleButtons(list);
        wireArticleIdCopyButtons(list);
        wirePremiumVideoButtons(list);
    }

    function renderArticleList() {
        const sourceId = $('sourceSelect').value;
        const showSource = !sourceId;
        setListPanelTitle('文章列表', `${articlesData.length}/${articleTotal}`);
        const list = $('articleList');
        const storyLoadMore = $('storyLoadMore');
        const articleLoadMore = $('articleLoadMore');
        if (storyLoadMore) storyLoadMore.style.display = 'none';
        if (!articlesData.length) {
            list.innerHTML = '<p class="text-muted">暂无文章。请点击「立即抓取」并确保 ingestion worker 正在运行。</p>';
            if (articleLoadMore) articleLoadMore.style.display = 'none';
            return;
        }
        list.innerHTML = articlesData.map((a) => buildArticleItemHtml(a, showSource)).join('');
        wireArticleListEvents(list);
        if (articleLoadMore) {
            articleLoadMore.style.display = articleOffset < articleTotal ? 'block' : 'none';
        }
    }

    async function loadArticles(append = false) {
        if (!append) {
            articleOffset = 0;
            articlesData = [];
        }
        const sourceId = $('sourceSelect').value;
        const q = $('searchInput').value.trim();
        const sort = $('sortSelect')?.value || 'published_desc';
        const grade = $('gradeSelect')?.value || '';
        const params = new URLSearchParams({
            limit: String(ARTICLE_PAGE),
            offset: String(articleOffset),
        });
        if (sourceId) params.set('source_id', sourceId);
        if (q) params.set('q', q);
        if (sort !== 'published_desc') params.set('sort', sort);
        if (grade) params.set('min_grade', grade);
        const data = await api(`/api/ingestion/articles?${params}`);
        const batch = data.articles || [];
        articlesData = append ? articlesData.concat(batch) : batch;
        articleTotal = data.total ?? articlesData.length;
        articleOffset = articlesData.length;
        renderArticleList();
    }

    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, (c) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
        })[c]);
    }

    function escapeAttr(s) {
        return escapeHtml(s).replace(/"/g, '&quot;');
    }

    function mediaUrl(path, cacheBust) {
        const p = String(path || '').trim();
        if (!p) return '';
        let url = p.startsWith('/') ? p : `/${p}`;
        if (cacheBust) {
            const token = encodeURIComponent(String(cacheBust));
            url += url.includes('?') ? `&v=${token}` : `?v=${token}`;
        }
        return url;
    }

    function coverMediaUrl(article) {
        const generated = article && article.generated_cover_path;
        if (generated) {
            return mediaUrl(generated, article.generated_cover_rev || article.generated_video_at || '');
        }
        return mediaUrl((article && article.cover_local_path) || '');
    }

    function collectVideoDraftPayloadFromForm() {
        const main1 = $('draftMainLine1');
        if (!main1) return null;
        return {
            main_line1: (main1.value || '').trim(),
            main_line2: ($('draftMainLine2')?.value || '').trim(),
            short_title: ($('draftShortTitle')?.value || '').trim(),
            sub_title: ($('draftSubTitle')?.value || '').trim(),
            sub_title2: ($('draftSubTitle2')?.value || '').trim(),
            summary: ($('draftSummary')?.value || '').trim(),
            tags: ($('draftTags')?.value || '').trim(),
            first_comment: ($('draftFirstCommentInput')?.value || '').trim(),
        };
    }

    function charHanUnits(ch) {
        if (!ch) return 0;
        const o = ch.codePointAt(0);
        if ((o >= 48 && o <= 57) || (o >= 65 && o <= 90) || (o >= 97 && o <= 122)) return 0.5;
        if ((o >= 0x3400 && o <= 0x9FFF) || (o >= 0xF900 && o <= 0xFAFF)) return 1;
        return 1;
    }

    function hanEquivLen(text) {
        let total = 0;
        for (const ch of String(text || '')) total += charHanUnits(ch);
        return total;
    }

    function draftLengthReminders(payload) {
        const notes = [];
        const checkUnits = (label, value, maxUnits) => {
            const text = String(value || '');
            if (!text) return;
            const units = hanEquivLen(text);
            if (units > maxUnits + 1e-9) {
                notes.push(`${label}约 ${units} 字，建议不超过 ${maxUnits} 字`);
            }
        };
        checkUnits('主标题第一行', payload.main_line1, 20);
        checkUnits('主标题第二行', payload.main_line2, 12);
        const shortTitle = String(payload.short_title || '');
        if ([...shortTitle].length > 16) {
            notes.push(`视频号短标题 ${[...shortTitle].length} 字，建议不超过 16 字`);
        }
        checkUnits('副标题', payload.sub_title, 15);
        checkUnits('副标题第二行', payload.sub_title2, 15);
        return notes;
    }

    function confirmOverlongDraft(payload) {
        const notes = draftLengthReminders(payload);
        if (!notes.length) return true;
        return window.confirm(
            '以下字段超出建议长度，保存后会按原文提交，不会自动截断：\n\n'
            + notes.join('\n')
            + '\n\n确定仍要提交吗？'
        );
    }

    async function saveVideoDraftFromForm(articleId) {
        const payload = collectVideoDraftPayloadFromForm();
        if (!payload) return false;
        if (!confirmOverlongDraft(payload)) return false;
        await api(`/api/ingestion/articles/${articleId}/video-draft`, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        return true;
    }

    function joinDraftLines(...parts) {
        return parts.map((p) => String(p || '').trim()).filter(Boolean).join('\n');
    }

    function draftFieldText(draft, field) {
        if (!draft) return '';
        switch (field) {
            case 'title':
                return joinDraftLines(draft.main_line1, draft.main_line2);
            case 'short_title':
                return String(draft.short_title || draft.main_line1 || '').trim();
            case 'subtitle':
                return joinDraftLines(draft.sub_title, draft.sub_title2);
            case 'summary':
                return String(draft.summary || '').trim();
            case 'tags':
                return String(draft.tags || '').trim();
            case 'first_comment':
                return String(draft.first_comment || '').trim();
            case 'all':
                return [
                    joinDraftLines(draft.main_line1, draft.main_line2),
                    String(draft.short_title || '').trim(),
                    joinDraftLines(draft.sub_title, draft.sub_title2),
                    String(draft.summary || '').trim(),
                    String(draft.tags || '').trim(),
                    String(draft.first_comment || '').trim(),
                ].filter(Boolean).join('\n\n');
            default:
                return '';
        }
    }

    function renderArticleIdLine(id, extraClass) {
        if (!id) return '';
        const cls = extraClass ? `article-id-line ${extraClass}` : 'article-id-line';
        return `<div class="${cls} small text-muted" title="文章唯一 ID">
            <span class="article-id-label">ID</span>
            <code class="article-id-code">${escapeHtml(id)}</code>
            <button type="button" class="btn btn-link btn-sm p-0 ml-1 copy-article-id-btn" data-article-id="${escapeHtml(id)}">复制</button>
            <a class="btn btn-link btn-sm p-0 ml-1" href="/media-jobs?article_id=${encodeURIComponent(id)}">出片任务</a>
            <button type="button" class="btn btn-link btn-sm p-0 ml-1 media-agent-btn" data-article-id="${escapeHtml(id)}" data-production-mode="narrated_cut">用 Agent 做这条</button>
            <button type="button" class="btn btn-link btn-sm p-0 ml-1 media-agent-btn" data-article-id="${escapeHtml(id)}" data-production-mode="digital_human_news">数字人口播快讯</button>
        </div>`;
    }

    async function openMediaAgent(articleId, productionMode = 'narrated_cut') {
        if (!articleId) throw new Error('没有找到这条资讯的 ID');
        const res = await api('/api/premium-videos', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ article_id: articleId, production_mode: productionMode }),
        });
        if (!res.job_id) throw new Error('服务端没有返回作品 ID');
        openInShell('/media-agent?work=' + encodeURIComponent(res.job_id));
    }

    async function renderPremiumHistory(article) {
        const bar = document.getElementById('premiumJobBar');
        if (!bar) return;
        bar.innerHTML = '';
    }

    function openInShell(path) {
        if (window.parent && window.parent !== window) {
            window.parent.postMessage({ type: 'ainews-open', href: path }, window.location.origin);
            return;
        }
        window.location.href = path;
    }

    function wirePremiumVideoButtons(root) {
        (root || document).querySelectorAll('.media-agent-btn').forEach((btn) => {
            if (btn.dataset.bound === '1') return;
            btn.dataset.bound = '1';
            btn.addEventListener('click', (event) => {
                event.stopPropagation();
                if (btn.disabled) return;
                btn.disabled = true;
                const originalLabel = btn.textContent;
                btn.textContent = '正在打开...';
                openMediaAgent(btn.dataset.articleId, btn.dataset.productionMode || 'narrated_cut')
                    .catch((err) => setStatus(`打开 Agent 失败: ${err.message}`, 'error'))
                    .finally(() => {
                        btn.disabled = false;
                        btn.textContent = originalLabel;
                    });
            });
        });
    }

    function wireArticleIdCopyButtons(root) {
        (root || document).querySelectorAll('.copy-article-id-btn').forEach((btn) => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const aid = btn.dataset.articleId;
                if (aid) copyTextToClipboard(aid, '文章 ID');
            });
        });
    }

    function copyTextToClipboard(text, label) {
        if (!text) {
            setStatus(`${label}为空，无法复制`, 'error');
            return;
        }
        const onOk = () => setStatus(`已复制${label}`, 'ok');
        const onFail = () => {
            const ta = document.createElement('textarea');
            ta.value = text;
            ta.style.position = 'fixed';
            ta.style.left = '-9999px';
            document.body.appendChild(ta);
            ta.select();
            try {
                document.execCommand('copy');
                onOk();
            } catch (e) {
                setStatus(`复制失败: ${e.message}`, 'error');
            }
            document.body.removeChild(ta);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(onOk).catch(onFail);
        } else {
            onFail();
        }
    }

    let hasCurrentPlaybook = false;
    let materialAdaptivePlaybook = true;
    let playbookPatternTotal = 0;
    let playbookDraftDebounceUntil = 0;

    function renderPlaybookRankPanel(data) {
        const panel = document.getElementById('playbookRankPanel');
        if (!panel) return;
        if (!data || !data.success) {
            panel.style.display = 'none';
            panel.innerHTML = '';
            return;
        }
        const sel = data.selection || {};
        const adaptive = data.material_adaptive_playbook !== false;
        if (!adaptive) {
            panel.style.display = '';
            panel.innerHTML = '<div class="small text-muted">设置中未开启「素材自适应打法」，出稿将始终使用当前打法；开启后可在此查看 Ranking。</div>';
            return;
        }
        const ranked = Array.isArray(data.ranked) ? data.ranked : [];
        const pre = data.prefiltered_from
            ? `<span class="text-muted">（从 ${data.prefiltered_from} 个模式预筛到 ${data.candidates_count || ranked.length} 个）</span>`
            : '';
        let headline = '';
        if (sel.fallback) {
            headline = `<div class="small text-warning mb-1">推荐不明显，已回退当前打法${sel.reason ? `：${escapeHtml(sel.reason)}` : ''}</div>`;
        } else {
            const name = escapeHtml(sel.pattern_name || '—');
            const conf = sel.confidence ? `（${escapeHtml(sel.confidence)}）` : '';
            const reason = sel.reason ? ` — ${escapeHtml(sel.reason)}` : '';
            headline = `<div class="small mb-1"><strong>推荐：</strong>${name}${conf}${reason}</div>`;
        }
        let list = '';
        if (ranked.length) {
            const rows = ranked.map((row, i) => {
                const mark = row.chosen ? ' ★' : '';
                const score = row.score != null ? Number(row.score).toFixed(2) : '—';
                const pname = escapeHtml(row.pattern_name || row.cluster_key || '—');
                const genre = row.genre_label ? ` · ${escapeHtml(row.genre_label)}` : '';
                const reason = row.reason ? `<div class="text-muted">${escapeHtml(row.reason)}</div>` : '';
                return `<li class="mb-1"><span class="text-muted">${i + 1}.</span> ${pname}${genre} <span class="text-muted">score ${score}</span>${mark}${reason}</li>`;
            }).join('');
            list = `<ol class="small pl-3 mb-0">${rows}</ol>`;
        } else {
            list = '<div class="small text-muted">无 Ranking 明细（模式库为空或未跑模型）。</div>';
        }
        panel.style.display = '';
        panel.innerHTML = `<div class="border rounded p-2 mt-2 bg-light"><div class="small font-weight-bold mb-1">打法 Ranking ${pre}</div>${headline}${list}</div>`;
    }

    async function runPlaybookRankPreview(articleId, article, btn) {
        if (!articleId || !btn) return;
        const panel = document.getElementById('playbookRankPanel');
        if (panel) {
            panel.style.display = '';
            panel.innerHTML = '<div class="small text-muted mt-2">正在 Ranking…</div>';
        }
        const label = btn.textContent;
        btn.disabled = true;
        btn.textContent = 'Ranking…';
        try {
            const material = (article.content_text || article.summary || '').trim();
            const data = await api('/api/copy-agent/rank-preview', {
                method: 'POST',
                body: JSON.stringify({
                    title: article.title || '',
                    content: material,
                    article_id: articleId,
                }),
            });
            renderPlaybookRankPanel(data);
            setStatus('打法 Ranking 完成', 'ok');
        } catch (err) {
            if (panel) {
                panel.style.display = '';
                panel.innerHTML = `<div class="small text-danger mt-2">${escapeHtml(err.message || 'Ranking 失败')}</div>`;
            }
            setStatus(err.message || 'Ranking 失败', 'error');
        } finally {
            btn.disabled = !hasCurrentPlaybook;
            btn.textContent = label;
        }
    }

    async function refreshPlaybookDraftArticleButton() {
        const btn = document.getElementById('playbookDraftArticleBtn');
        const rankBtn = document.getElementById('playbookRankPreviewBtn');
        const hint = document.getElementById('playbookDraftColdHint');
        if (!btn) return;
        try {
            const data = await api('/api/copy-agent/settings');
            hasCurrentPlaybook = !!data.has_current;
            materialAdaptivePlaybook = data.material_adaptive_playbook !== false;
            try {
                const lib = await api('/api/copy-agent/patterns');
                playbookPatternTotal = Number(lib.total) || 0;
            } catch (_e) {
                playbookPatternTotal = 0;
            }
            btn.disabled = !hasCurrentPlaybook;
            const adaptive = materialAdaptivePlaybook;
            btn.textContent = adaptive ? '按推荐打法出稿' : '按当前打法出稿';
            btn.title = hasCurrentPlaybook
                ? (adaptive ? '按素材从模式库推荐打法并写入成片文案' : '用当前打法生成出片文案并写入成片素材')
                : '先在打法学习发布当前打法';
            if (hint) {
                hint.style.display = playbookPatternTotal > 0 && playbookPatternTotal < 3 ? '' : 'none';
            }
            if (rankBtn) {
                rankBtn.disabled = !hasCurrentPlaybook;
                rankBtn.title = hasCurrentPlaybook
                    ? '按本文标题与正文预览模式库 Ranking（会调用模型，不写稿）'
                    : '先在打法学习发布当前打法';
            }
        } catch (err) {
            hasCurrentPlaybook = false;
            btn.disabled = true;
            btn.title = '先在打法学习发布当前打法';
            if (rankBtn) {
                rankBtn.disabled = true;
                rankBtn.title = '先在打法学习发布当前打法';
            }
        }
    }

    async function generatePlaybookDraftForArticle(articleId, btn) {
        if (!articleId || !btn) return;
        const now = Date.now();
        if (now < playbookDraftDebounceUntil) return;
        playbookDraftDebounceUntil = now + 2000;
        const forceEl = document.getElementById('playbookForceCurrentCheck');
        if (forceEl && materialAdaptivePlaybook) {
            btn.textContent = forceEl.checked ? '按当前打法出稿' : '按推荐打法出稿';
        }
        const label = btn.textContent;
        btn.disabled = true;
        btn.textContent = '出稿中…';
        try {
            const updated = await api(`/api/ingestion/articles/${articleId}/playbook-draft`, { method: 'POST' });
            const vd = updated && updated.video_draft;
            const pattern = vd && vd.pattern_name ? vd.pattern_name : '当前打法';
            const base = materialAdaptivePlaybook ? '已按推荐打法写入成片文案' : '已按当前打法写入成片文案';
            setStatus(`${base}（使用打法：${pattern}）`, 'ok');
            await selectArticle(articleId);
        } catch (err) {
            setStatus(err.message || '出稿失败', 'error');
        } finally {
            btn.textContent = label;
            btn.disabled = !hasCurrentPlaybook;
        }
    }

    function renderDraftCopyButtons(article) {
        if (!article.generated_video_path || !article.video_draft) return '';
        return `<div class="draft-copy-actions mt-2 d-flex flex-wrap gap-2">
            <button type="button" class="btn btn-sm btn-outline-secondary copy-draft-btn" data-copy-field="title">复制标题</button>
            <button type="button" class="btn btn-sm btn-outline-secondary copy-draft-btn" data-copy-field="short_title">复制短标题</button>
            <button type="button" class="btn btn-sm btn-outline-secondary copy-draft-btn" data-copy-field="subtitle">复制副标题</button>
            <button type="button" class="btn btn-sm btn-outline-secondary copy-draft-btn" data-copy-field="summary">复制摘要</button>
            <button type="button" class="btn btn-sm btn-outline-secondary copy-draft-btn" data-copy-field="tags">复制标签</button>
            <button type="button" class="btn btn-sm btn-outline-secondary copy-draft-btn" data-copy-field="first_comment">复制首评</button>
            <button type="button" class="btn btn-sm btn-outline-primary copy-draft-btn" data-copy-field="all">一键复制全部</button>
        </div>`;
    }

    function wireDraftCopyButtons(draft) {
        const labels = {
            title: '标题',
            short_title: '视频号短标题',
            subtitle: '副标题',
            summary: '摘要',
            tags: '标签',
            first_comment: '首评',
            all: '标题、短标题、副标题、摘要、标签、首评',
        };
        document.querySelectorAll('.copy-draft-btn').forEach((btn) => {
            btn.onclick = () => {
                const field = btn.dataset.copyField;
                copyTextToClipboard(draftFieldText(draft, field), labels[field] || '内容');
            };
        });
    }

    const MEDIA_PIPELINE_STEP_LABELS = {
        score_images: '评估配图',
        generate_content: '生成文案',
        prepare_video: '准备视频数据',
        clean_watermarks: '去水印',
        render_video: '渲染视频',
        render_cover: '渲染封面',
        prepend_cover_intro: '封面片头',
    };

    function formatPrepStepDetail(data) {
        if (data == null) return { state: 'muted', detail: '—' };
        if (typeof data !== 'object') return { state: 'muted', detail: String(data) };
        if (data.error) return { state: 'danger', detail: String(data.error) };
        if (data.skipped) {
            const reason = data.reason ? String(data.reason) : '已跳过';
            return { state: 'muted', detail: reason };
        }
        if (data.success === false) {
            return { state: 'danger', detail: String(data.error || '失败') };
        }
        const parts = [];
        if (data.video_path) parts.push('视频已生成');
        if (data.cover_path) parts.push('封面已生成');
        if (data.model) parts.push(`模型 ${data.model}`);
        if (data.reused_existing_draft) parts.push('复用已有文案');
        if (data.used_fallback_draft) parts.push('使用兜底文案');
        if (data.success === true) parts.push('成功');
        if (parts.length) return { state: 'ok', detail: parts.join(' · ') };
        return { state: 'ok', detail: '完成' };
    }

    function renderMediaPipelineDiagnostics(article) {
        const prep = article.video_prep_status;
        const pipeStatus = article.media_pipeline_status || '';
        const hasPrep = prep && typeof prep === 'object';
        if (!hasPrep && !pipeStatus) return '';

        const failed = pipeStatus === 'failed' || (hasPrep && prep.success === false && !prep.video_rendered);
        const open = failed;

        const errors = hasPrep && Array.isArray(prep.errors) ? prep.errors.filter(Boolean) : [];
        const steps = hasPrep && prep.steps && typeof prep.steps === 'object' ? prep.steps : {};
        const stepKeys = Object.keys(steps);

        const meta = [];
        if (hasPrep && prep.started_at) meta.push(`开始 ${formatBeijingDateTime(prep.started_at)}`);
        if (hasPrep && prep.finished_at) meta.push(`结束 ${formatBeijingDateTime(prep.finished_at)}`);
        if (prep?.render_template_id) meta.push(`模板 ${prep.render_template_id}`);
        if (prep?.layout_kind) meta.push(`版式 ${prep.layout_kind}`);

        let outcome;
        if (pipeStatus === 'running') outcome = '出片中';
        else if (pipeStatus === 'pending') outcome = '排队中';
        else if (hasPrep && prep.video_rendered) outcome = '视频已渲染';
        else if (failed) outcome = '出片失败';
        else if (pipeStatus === 'succeeded') outcome = '已出片';
        else outcome = pipeStatus || '—';

        let errorsHtml = '';
        if (errors.length) {
            errorsHtml = `<ul class="media-pipeline-diag-errors">${errors.map((e) => `<li>${escapeHtml(e)}</li>`).join('')}</ul>`;
        } else if (failed) {
            errorsHtml = '<p class="small text-muted mb-2">暂无汇总错误列表，请查看下方各步骤或用户菜单「日志」。</p>';
        }

        const stepsHtml = stepKeys.length
            ? `<table class="media-pipeline-diag-steps"><thead><tr><th scope="col">步骤</th><th scope="col">结果</th></tr></thead><tbody>${stepKeys.map((key) => {
                const { state, detail } = formatPrepStepDetail(steps[key]);
                const label = MEDIA_PIPELINE_STEP_LABELS[key] || key;
                return `<tr><td>${escapeHtml(label)}</td><td class="media-pipeline-diag-${state}">${escapeHtml(detail.slice(0, 800))}</td></tr>`;
            }).join('')}</tbody></table>`
            : '<p class="small text-muted mb-0">尚无步骤记录（可能尚未执行，或 ingestion worker 未运行）。</p>';

        let autoPubHtml = '';
        const autoPub = prep?.auto_publish;
        if (autoPub && typeof autoPub === 'object' && (autoPub.success === false || autoPub.error)) {
            autoPubHtml = `<div class="small text-warning mt-2">自动发布：${escapeHtml(autoPub.error || '未入队')}</div>`;
        }

        return `<details class="media-pipeline-diagnostics mb-3"${open ? ' open' : ''}>
            <summary class="media-pipeline-diagnostics-summary">
                <span class="media-pipeline-diagnostics-title">出片诊断</span>
                <span class="media-pipeline-diagnostics-meta">${escapeHtml(outcome)}${meta.length ? ` · ${escapeHtml(meta.join(' · '))}` : ''}</span>
            </summary>
            <div class="media-pipeline-diagnostics-body">
                ${errorsHtml}
                ${stepsHtml}
                ${autoPubHtml}
            </div>
        </details>`;
    }

    function describeVideoDraftSource(draft) {
        if (!draft || typeof draft !== 'object') return '';
        const attr = String(draft.playbook_attribution || '').trim();
        const labelByAttr = {
            playbook: '打法出稿',
            edited: '人工改稿',
            regenerated: '宪法提示词（重新生成文案）',
            fact_gate_fallback: '打法未过闸，已用宪法版',
            generation_fallback: '打法失败，已用兜底文案',
        };
        let label = labelByAttr[attr] || (attr ? `其他（${attr}）` : '宪法提示词（未标记打法，多为较早自动出片）');
        const parts = [label];
        const pattern = String(draft.pattern_name || '').trim();
        if (pattern) parts.push(`模式：${pattern}`);
        const conf = String(draft.playbook_selection_confidence || '').trim();
        if (conf) parts.push(`置信：${conf}`);
        if (draft.playbook_selection_fallback) parts.push('推荐不明显，已回退当前打法');
        const reason = String(draft.playbook_selection_reason || '').trim();
        if (reason) parts.push(reason);
        return parts.join(' · ');
    }

    function renderVideoDraftPanel(article) {
        const draft = article.video_draft;
        if (!draft && !article.generated_video_path && !article.generated_cover_path) return '';
        const lines = [];
        if (draft) {
            const draftHint = draft.poster_copy
                ? '海报快讯画面按以下标题和正文生成。要修改视频号标题，请同步修改“视频号短标题”。保存后发布预览会使用编辑后的信息。'
                : '修改标题后点「保存文案」或「重新出片」（重新出片会先自动保存）。已有文案时重新出片不会用 AI 覆盖此处内容；「按当前打法重新出片」会重新生成文案。';
            lines.push(`<div class="video-draft-edit-form small">
                <p class="text-muted mb-2">${draftHint}</p>
                <label class="field-label" for="draftMainLine1">主标题第一行</label>
                <input id="draftMainLine1" class="form-control form-control-sm mb-2" type="text" value="${escapeAttr(draft.main_line1 || '')}">
                <label class="field-label" for="draftMainLine2">主标题第二行</label>
                <input id="draftMainLine2" class="form-control form-control-sm mb-2" type="text" value="${escapeAttr(draft.main_line2 || '')}">
                <label class="field-label" for="draftShortTitle">视频号短标题</label>
                <input id="draftShortTitle" class="form-control form-control-sm mb-2" type="text" value="${escapeAttr(draft.short_title || '')}">
                <label class="field-label" for="draftSubTitle">副标题</label>
                <input id="draftSubTitle" class="form-control form-control-sm mb-2" type="text" value="${escapeAttr(draft.sub_title || '')}">
                <label class="field-label" for="draftSubTitle2">副标题第二行</label>
                <input id="draftSubTitle2" class="form-control form-control-sm mb-2" type="text" value="${escapeAttr(draft.sub_title2 || '')}">
                <label class="field-label" for="draftSummary">摘要</label>
                <textarea id="draftSummary" class="form-control form-control-sm mb-2" rows="2">${escapeHtml(draft.summary || '')}</textarea>
                <label class="field-label" for="draftTags">标签</label>
                <input id="draftTags" class="form-control form-control-sm mb-2" type="text" value="${escapeAttr(draft.tags || '')}">
                <label class="field-label" for="draftFirstCommentInput">首评</label>
                <textarea id="draftFirstCommentInput" class="form-control form-control-sm mb-2" rows="2" placeholder="15~50字，问句优先">${escapeHtml(draft.first_comment || '')}</textarea>
                <div class="d-flex flex-wrap gap-2 mt-1">
                    <button type="button" class="btn btn-sm btn-primary" id="saveVideoDraftBtn">保存文案</button>
                    <button type="button" class="btn btn-sm btn-outline-primary" id="regenerateVideoDraftBtn" title="${draft.poster_copy ? '按海报快讯规则重新生成封面、正文和发布文案' : '按系统配置中的标题与摘要提示词重新调用模型生成'}">${draft.poster_copy ? '按海报快讯方案重写' : '重新生成文案'}</button>
                </div>
            </div>`);
        }
        const status = article.media_pipeline_status || '';
        const playbookNote = (() => {
            const vd = article.video_draft;
            if (!vd) return '';
            if (vd.poster_copy && vd.poster_copy.fallback) {
                const issues = Array.isArray(vd.poster_copy.fact_gate_violations)
                    ? vd.poster_copy.fact_gate_violations.join('、') : '';
                const reason = vd.poster_copy.generation_error || issues || '原稿不完整或未通过数字核对';
                return `<span class="small text-warning ml-2" title="${escapeHtml(reason)}">海报文案使用保守回退稿：${escapeHtml(reason)}</span>`;
            }
            if (vd.playbook_attribution === 'fact_gate_fallback') {
                let reason = (vd.fact_gate_reason || '').trim();
                if (!reason && Array.isArray(vd.fact_gate_violations) && vd.fact_gate_violations.length) {
                    reason = '素材中找不到对应出处：' + vd.fact_gate_violations.slice(0, 6).join('、');
                }
                if (!reason) {
                    reason = '口播数字/比较级与素材正文不一致（事实闸门）';
                }
                return `<span class="small text-warning ml-2" title="自动出片时打法稿未通过事实核对，成片文案改回宪法提示词生成">打法未过闸，已用宪法版：${escapeHtml(reason)}</span>`;
            }
            if (vd.playbook_attribution === 'generation_fallback') {
                const prep = article.video_prep_status;
                const gcErr =
                    (vd.generation_error || prep?.steps?.generate_content?.error || '').trim();
                let msg = '打法生成失败，已用标题/摘要兜底（无口播、标签等）';
                if (/Insufficient Balance|402/.test(gcErr)) {
                    msg =
                        '模型账户余额不足，完整文案未生成。请充值语言模型账户后，点「按推荐打法出稿」或「按当前打法重新出片」。';
                } else if (gcErr) {
                    msg += '：' + gcErr.slice(0, 160);
                }
                return `<span class="small text-warning ml-2" title="${escapeHtml(gcErr)}">${escapeHtml(msg)}</span>`;
            }
            return '';
        })();
        const posterAngle = POSTER_EDITORIAL_ANGLE_LABELS[draft?.poster_copy?.editorial_angle] || '';
        const sourceDescription = draft
            ? draft.poster_copy
                ? `海报快讯方案${posterAngle ? ` · ${posterAngle}` : ''}`
                : describeVideoDraftSource(draft)
            : '';
        const sourceLine = draft
            ? `<div class="small mb-2 video-draft-source-line"><span class="text-muted">文案来源：</span>${escapeHtml(sourceDescription)}${draft.poster_copy ? '' : ' · <a href="/pattern-lab">打法学习</a>'}</div>`
            : '';
        const statusBadge = status === 'succeeded' ? '<span class="badge badge-success">已出片</span>'
            : status === 'running' ? '<span class="badge badge-warning">出片中</span>'
            : status === 'pending' ? '<span class="badge badge-info">排队中</span>'
            : status === 'failed' ? '<span class="badge badge-danger">出片失败</span>' : '';
        const videoCacheKey = article.generated_video_at || article.media_pipeline_status || '';
        const videoBlock = article.generated_video_path
            ? `<div class="mt-2"><video src="${mediaUrl(article.generated_video_path, videoCacheKey)}" controls style="max-width:100%;max-height:320px;border-radius:8px;"></video>
               <div class="mt-1"><a class="btn btn-sm btn-outline-primary" href="${mediaUrl(article.generated_video_path, videoCacheKey)}" download>下载视频</a></div></div>`
            : '';
        const coverBlock = article.generated_cover_path
            ? `<div class="mt-2">
                <div class="small text-muted mb-1">发布封面</div>
                <img src="${coverMediaUrl(article)}" alt="发布封面"
                     style="max-width:100%;max-height:240px;border-radius:8px;border:1px solid #e2e8f0;" />
                <div class="mt-1 d-flex flex-wrap gap-2">
                    <a class="btn btn-sm btn-outline-secondary" href="${coverMediaUrl(article)}" download>下载封面</a>
                    <button type="button" class="btn btn-sm btn-outline-primary" id="retryCoverBtn">重做封面</button>
                </div>
               </div>`
            : `<div class="mt-2">
                <div class="small text-muted mb-1">发布封面</div>
                <p class="small text-muted mb-1">尚未生成封面</p>
                <button type="button" class="btn btn-sm btn-outline-primary" id="retryCoverBtn">生成封面</button>
               </div>`;
        const bgmChoice = article.video_prep_status?.steps?.bgm;
        const bgmLabel = bgmChoice?.name || bgmChoice?.topic_label || article.selected_bgm_path || '';
        const bgmStatus = bgmChoice?.path
            ? `${bgmChoice?.reason ? ` · ${escapeHtml(bgmChoice.reason)}` : ''}${bgmChoice?.fallback ? ' · 题材曲缺失，已回退' : ''}`
            : bgmChoice?.reason ? ` · ${escapeHtml(bgmChoice.reason)}` : '';
        const bgm = bgmChoice || article.selected_bgm_path
            ? `<div class="small text-muted">配乐：${escapeHtml(bgmLabel || '无')} ${bgmStatus}</div>`
            : '';
        return `<div class="video-draft-panel mb-3 p-2 border rounded">
            <div class="d-flex align-items-center gap-2 mb-2"><strong>AI 成片素材</strong>${statusBadge}${playbookNote}</div>
            ${sourceLine}
            ${lines.join('')}
            ${renderDraftCopyButtons(article)}
            ${bgm}
            ${coverBlock}
            ${videoBlock}
            <div class="viral-ref-bind mb-2 p-2 border rounded" id="viralRefBindBox">
                <div class="small font-weight-bold mb-1">爆款拆解</div>
                <p class="small text-muted mb-1" id="viralRefBindStatus">加载绑定…</p>
                <select id="viralRefJobSelect" class="form-control mb-2" style="max-width:320px;">
                    <option value="">选择已拆解的参考任务</option>
                </select>
                <button type="button" class="btn btn-sm btn-outline-primary" id="viralRefBindBtn">绑定 / 更换</button>
                <button type="button" class="btn btn-sm btn-outline-secondary ml-1" id="viralRefUnbindBtn">解绑</button>
                <button type="button" class="btn btn-sm btn-primary ml-1" id="viralRefDraftBtn">生成草稿</button>
                <button type="button" class="btn btn-sm btn-success ml-1" id="viralRefRenderBtn" disabled>一键渲染</button>
            </div>
            <div class="mt-2">
                <select id="retryTemplateSelect" class="form-control mb-2" style="max-width:280px;">
                    <option value="">成片模板（系统默认）</option>
                </select>
                <button class="btn btn-sm btn-outline-secondary" id="retryMediaBtn">重新出片</button>
                <button class="btn btn-sm btn-outline-secondary ml-1" id="rerenderPlaybookBtn" type="button">按当前打法重新出片</button>
                <label class="btn btn-sm btn-outline-secondary mb-0 ml-1" style="cursor:pointer;">
                    <input type="checkbox" id="useStoryImagesCheck" class="mr-1" style="vertical-align:middle;" />
                    使用同题图片
                </label>
                <label class="btn btn-sm btn-outline-secondary mb-0 ml-1" style="cursor:pointer;" title="勾选后会重新调用视觉模型评分，较慢">
                    <input type="checkbox" id="forceScoreImagesCheck" class="mr-1" style="vertical-align:middle;" />
                    重新评估配图
                </label>
                ${article.generated_video_path ? '<button class="btn btn-sm btn-success ml-1" id="publishVideoBtn" type="button">一键发布</button>' : ''}
                <a class="btn btn-sm btn-primary ml-1" href="/?from=ingestion&article_id=${encodeURIComponent(article.id)}">打开主页编辑</a>
            </div>
        </div>`;
    }

    async function selectArticle(id) {
        selectedArticleId = id;
        selectedPrepare = null;
        $('useOnHomeBtn').disabled = false;
        if (viewMode === 'list') {
            renderArticleList();
        } else {
            renderStoryTree();
        }
        const [article, related] = await Promise.all([
            api(`/api/ingestion/articles/${id}`),
            api(`/api/ingestion/articles/${id}/related`).catch(() => ({ articles: [], assets: [] })),
        ]);
        detailImageCache = [];
        const articleImgs = (article.images || []).filter((img) => img.local_path && img.download_status === 'ok');
        const relatedImgs = (related.assets || [])
            .filter((asset) => asset.source_article_id !== id && asset.local_path)
            .map((asset) => ({
                local_path: asset.local_path,
                relevance_grade: asset.relevance_grade,
                relevance_score: asset.relevance_score,
                relevance_rank: asset.relevance_rank,
                sort_order: asset.sort_order || 0,
                verdict: asset.verdict,
                caption: asset.caption,
                content_description: asset.content_description,
                cover_fit_score: asset.cover_fit_score,
                flash_fit_score: asset.flash_fit_score,
                figure_prominence_score: asset.figure_prominence_score,
                orientation: asset.orientation,
                is_animated: asset.is_animated,
                width: asset.width,
                height: asset.height,
                score_breakdown: asset.score_breakdown,
            }));
        const failedCount = (article.images || []).filter((img) => img.download_status !== 'ok').length;
        const relatedArticles = (related.articles || [])
            .map((a) => `<li class="small">${escapeHtml(a.title)} <span class="text-muted">(${a.role})</span></li>`)
            .join('');
        const views = formatViewCount(article.view_count);
        const prepNote = article.generated_video_path
            ? `<p class="small text-success mb-2">✓ 已自动生成视频 · ${article.generated_video_at ? formatBeijingDateTime(article.generated_video_at) : ''}</p>`
            : article.video_prep_at
            ? `<p class="small text-success mb-2">✓ 主页素材已就绪 · ${formatBeijingDateTime(article.video_prep_at)}</p>`
            : (article.media_pipeline_status === 'pending' || article.media_pipeline_status === 'running'
                ? '<p class="small text-warning mb-2">媒体流水线处理中（配图/文案/出片）…</p>'
                : (article.score_grade === 'S' || (article.score_total != null && article.score_total >= 80)
                    ? '<p class="small text-muted mb-2">高分文章将自动排队出片（需 worker 运行 + API Key）</p>'
                    : ''));
        $('articleDetail').innerHTML = `
            <h5>${escapeHtml(article.title)}</h5>
            ${renderArticleIdLine(article.id, 'article-detail-id')}
            <div class="mb-2" id="premiumJobBar"></div>
            <p class="small text-muted">${views || '浏览量未知'} · ${article.published_at ? formatBeijingDateTime(article.published_at) : '—'}</p>
            ${prepNote}
            ${renderMediaPipelineDiagnostics(article)}
            ${renderVideoDraftPanel(article)}
            <p class="small"><a href="${article.canonical_url}" target="_blank">${article.canonical_url}</a></p>
            <p>${escapeHtml(article.summary || '')}</p>
            ${renderScorePanel(article)}
            ${renderImageGrid(articleImgs, { title: '本文图片', emptyText: '无本地图片' })}
            ${failedCount ? `<div class="small text-muted mb-2">另有 ${failedCount} 张图片未下载到本地（常见原因：微信 CDN 防盗链占位图、链接过期）。微信图片会自动尝试 mp.weixin.qq.com Referer；仍失败可运行 <code>python scripts/retry_failed_ingestion_images.py ${escapeHtml(article.source_id)}</code> 重试</div>` : ''}
            ${related.articles && related.articles.length ? `
            <div class="mb-2"><strong>同题相关 (${related.story_id || ''})</strong>
                <ul class="mb-1 pl-3">${relatedArticles}</ul>
            </div>` : ''}
            ${relatedImgs.length ? renderImageGrid(relatedImgs, { title: '同题可合并图片', emptyText: '' }) : ''}
            <div style="white-space:pre-wrap;font-size:14px;max-height:240px;overflow:auto;border:1px solid #eee;padding:10px;border-radius:8px;">${escapeHtml((article.content_text || '').slice(0, 3000))}</div>
            <p class="small text-muted mb-1" id="playbookDraftColdHint" style="display:none">模式少于 3 个，建议先在打法学习拆卡；仍会按推荐逻辑尝试。</p>
            <div class="mt-3 d-flex flex-wrap align-items-center gap-2">
                <label class="small mb-0 d-inline-flex align-items-center" style="cursor:pointer;">
                    <input type="checkbox" id="playbookForceCurrentCheck" class="mr-1" />
                    本条固定当前打法
                </label>
                <button class="btn btn-sm btn-outline-primary" id="playbookDraftArticleBtn" type="button" disabled title="先在打法学习发布当前打法">按当前打法出稿</button>
                <button class="btn btn-sm btn-outline-secondary" id="playbookRankPreviewBtn" type="button" disabled title="预览打法 Ranking">打法 Ranking</button>
                <button class="btn btn-sm btn-outline-secondary" id="scoreRuleBtn">规则评分</button>
                <button class="btn btn-sm btn-outline-primary" id="scoreLlmBtn">规则+AI评语</button>
                <button class="btn btn-sm btn-outline-info" id="scoreImagesBtn">评估配图</button>
                <button class="btn btn-sm btn-outline-primary" id="markSelectBtn">标记已选</button>
                <button class="btn btn-sm btn-primary" id="prepareBtn">准备主页数据（含同题图）</button>
                <button class="btn btn-sm btn-outline-warning" id="rerenderVideoBtn">重新出片</button>
                <label class="small mb-0 d-inline-flex align-items-center" style="cursor:pointer;">
                    <input type="checkbox" id="rerenderUseStoryImagesCheck" class="mr-1" />
                    使用同题图片
                </label>
                <label class="small mb-0 d-inline-flex align-items-center" style="cursor:pointer;" title="勾选后会重新调用视觉模型评分，较慢">
                    <input type="checkbox" id="rerenderForceScoreImagesCheck" class="mr-1" />
                    重新评估配图
                </label>
            </div>
            <div id="playbookRankPanel" style="display:none"></div>
            <pre class="meta mt-2" id="prepareMeta" style="display:none"></pre>
        `;
        wireArticleIdCopyButtons($('articleDetail'));
        renderPremiumHistory(article).catch((err) => setStatus(err.message, 'error'));
        refreshPlaybookDraftArticleButton();
        const playbookDraftBtn = document.getElementById('playbookDraftArticleBtn');
        if (playbookDraftBtn) {
            playbookDraftBtn.onclick = () => generatePlaybookDraftForArticle(id, playbookDraftBtn);
        }
        const playbookRankBtn = document.getElementById('playbookRankPreviewBtn');
        if (playbookRankBtn) {
            playbookRankBtn.onclick = () => runPlaybookRankPreview(id, article, playbookRankBtn);
        }
        const rankPanel = document.getElementById('playbookRankPanel');
        if (rankPanel) {
            rankPanel.style.display = 'none';
            rankPanel.innerHTML = '';
        }
        const forceCurrentCheck = document.getElementById('playbookForceCurrentCheck');
        if (forceCurrentCheck) {
            forceCurrentCheck.checked = !!article.playbook_force_current;
            forceCurrentCheck.onchange = async () => {
                try {
                    await api(`/api/ingestion/articles/${id}/playbook-flags`, {
                        method: 'PATCH',
                        body: JSON.stringify({
                            force_current_playbook: forceCurrentCheck.checked,
                        }),
                    });
                    setStatus(forceCurrentCheck.checked ? '已固定本条用当前打法' : '已恢复推荐打法', 'ok');
                    await refreshPlaybookDraftArticleButton();
                } catch (err) {
                    setStatus(err.message || '保存失败', 'error');
                    forceCurrentCheck.checked = !forceCurrentCheck.checked;
                }
            };
        }
        $('markSelectBtn').onclick = async () => {
            await api(`/api/ingestion/articles/${id}/select`, { method: 'POST' });
            setStatus('已标记为 selected', 'ok');
            refreshMainList();
        };
        $('scoreRuleBtn').onclick = () => runScore(id, false);
        $('scoreLlmBtn').onclick = () => runScore(id, true);
        $('scoreImagesBtn').onclick = () => runScoreImages(id);
        $('prepareBtn').onclick = () => prepareForHome(id);
        const rerenderBtn = document.getElementById('rerenderVideoBtn');
        if (rerenderBtn) {
            rerenderBtn.onclick = () => retryMediaPipeline(id, {
                storyCheckboxId: 'rerenderUseStoryImagesCheck',
                forceScoreCheckboxId: 'rerenderForceScoreImagesCheck',
                button: rerenderBtn,
            });
        }
        const retryBtn = document.getElementById('retryMediaBtn');
        if (retryBtn) {
            retryBtn.onclick = () => retryMediaPipeline(id, {
                storyCheckboxId: 'useStoryImagesCheck',
                forceScoreCheckboxId: 'forceScoreImagesCheck',
                button: retryBtn,
            });
        }
        bindViralRefPanel(id);
        const rerenderPlaybookBtn = document.getElementById('rerenderPlaybookBtn');
        if (rerenderPlaybookBtn) {
            rerenderPlaybookBtn.onclick = async () => {
                const templateId = selectedRetryTemplateId();
                const isPosterTemplate = templateId === 'tech_news_poster';
                setStatus(
                    isPosterTemplate ? '正在按海报快讯方案生成文案并出片…' : '正在按当前打法重新出片…',
                    'muted',
                );
                rerenderPlaybookBtn.disabled = true;
                try {
                    const playbookQs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : '';
                    await api(`/api/ingestion/articles/${id}/rerender-playbook${playbookQs}`, { method: 'POST' });
                    setStatus(
                        isPosterTemplate ? '已按海报快讯方案更新文案并出片' : '已按当前打法重新出片',
                        'ok',
                    );
                    selectArticle(id);
                    refreshMainList();
                } catch (e) {
                    setStatus(e.message, 'error');
                } finally {
                    rerenderPlaybookBtn.disabled = false;
                }
            };
        }
        fillRetryTemplateSelect();
        const retryCoverBtn = document.getElementById('retryCoverBtn');
        if (retryCoverBtn) {
            retryCoverBtn.onclick = async () => {
                setStatus('正在生成封面…', 'muted');
                retryCoverBtn.disabled = true;
                try {
                    const templateId = selectedRetryTemplateId();
                    const coverQs = templateId ? `?template_id=${encodeURIComponent(templateId)}` : '';
                    const res = await api(`/api/ingestion/articles/${id}/cover/retry${coverQs}`, { method: 'POST' });
                    setStatus(res.cover_path ? '封面已更新' : '封面生成完成', 'ok');
                    selectArticle(id);
                    refreshMainList();
                } catch (e) {
                    setStatus(e.message, 'error');
                } finally {
                    retryCoverBtn.disabled = false;
                }
            };
        }
        const saveVideoDraftBtn = document.getElementById('saveVideoDraftBtn');
        if (saveVideoDraftBtn) {
            saveVideoDraftBtn.onclick = async () => {
                saveVideoDraftBtn.disabled = true;
                try {
                    const saved = await saveVideoDraftFromForm(id);
                    if (!saved) {
                        setStatus('已取消保存', 'muted');
                        return;
                    }
                    setStatus('成片文案已保存', 'ok');
                    selectArticle(id);
                } catch (e) {
                    setStatus(e.message, 'error');
                } finally {
                    saveVideoDraftBtn.disabled = false;
                }
            };
        }
        const regenerateVideoDraftBtn = document.getElementById('regenerateVideoDraftBtn');
        if (regenerateVideoDraftBtn) {
            regenerateVideoDraftBtn.onclick = async () => {
                if (!window.confirm('将用 AI 覆盖当前表单中的成片文案（未保存的手动修改会丢失），是否继续？')) {
                    return;
                }
                regenerateVideoDraftBtn.disabled = true;
                const label = regenerateVideoDraftBtn.textContent;
                regenerateVideoDraftBtn.textContent = '生成中…';
                try {
                    setStatus('正在重新生成文案…', 'muted');
                    await api(`/api/ingestion/articles/${id}/video-draft/regenerate`, { method: 'POST' });
                    setStatus('文案已重新生成', 'ok');
                    selectArticle(id);
                    refreshMainList();
                } catch (e) {
                    setStatus(e.message, 'error');
                } finally {
                    regenerateVideoDraftBtn.textContent = label;
                    regenerateVideoDraftBtn.disabled = false;
                }
            };
        }
        if (article.generated_video_path && article.video_draft) {
            wireDraftCopyButtons(article.video_draft);
        }
        bindImagePreviewEvents();
        const publishBtn = document.getElementById('publishVideoBtn');
        if (publishBtn && article.generated_video_path) {
            publishBtn.onclick = () => {
                if (typeof window.openPublishModal !== 'function') {
                    setStatus('发布模块未加载，请刷新页面', 'error');
                    return;
                }
                window.openPublishModal({
                    videoPath: article.generated_video_path,
                    coverPath: article.generated_cover_path || null,
                    draft: article.video_draft || {},
                    sourceType: 'ingestion',
                    sourceId: article.id,
                });
            };
        }
    }

    async function runScore(id, useLlm) {
        setStatus(useLlm ? '正在生成规则分与 AI 评语…' : '正在生成规则评分…', 'muted');
        try {
            const res = await api(`/api/ingestion/articles/${id}/score`, {
                method: 'POST',
                body: JSON.stringify({ use_llm: useLlm }),
            });
            setStatus(
                `评分完成：行业 ${res.score_grade} ${Math.round(res.score_total)} 分` +
                    (res.viral_score_grade
                        ? ` · 传播 ${res.viral_score_grade} ${Math.round(res.viral_score_total || 0)} 分`
                        : '') +
                    (res.publish_tier
                        ? ` · ${PUBLISH_TIER_LABELS[res.publish_tier] || res.publish_tier}`
                        : '') +
                    (res.rule_grade && res.rule_grade !== res.score_grade
                        ? `（规则 ${res.rule_grade}→LLM 修正）`
                        : '') +
                    (res.llm_used ? '（含 AI 评语）' : ''),
                'ok'
            );
            selectArticle(id);
            refreshMainList();
        } catch (e) {
            setStatus(e.message, 'error');
        }
    }

    async function scoreBatch() {
        const sourceId = $('sourceSelect').value;
        setStatus('批量规则评分中…', 'muted');
        try {
            const res = await api('/api/ingestion/articles/score-batch', {
                method: 'POST',
                body: JSON.stringify({ source_id: sourceId || null, use_llm: false, limit: 100 }),
            });
            setStatus(`已评分 ${res.count} 篇`, 'ok');
            refreshMainList();
        } catch (e) {
            setStatus(e.message, 'error');
        }
    }

    async function scoreEditorialBatch() {
        const button = $('editorialScoreBatchBtn');
        button.disabled = true;
        setStatus('正在补评内容价值…', 'muted');
        try {
            const res = await api('/api/ingestion/articles/editorial-score-batch', {
                method: 'POST',
                body: JSON.stringify({ source_id: $('sourceSelect').value || null }),
            });
            setStatus(`已补评 ${res.updated} 篇 · 剩余 ${res.remaining} 篇`, 'ok');
            await refreshMainList();
        } catch (e) {
            setStatus(e.message, 'error');
        } finally {
            button.disabled = false;
        }
    }

    async function bindViralRefPanel(articleId) {
        const statusEl = document.getElementById('viralRefBindStatus');
        const selectEl = document.getElementById('viralRefJobSelect');
        const bindBtn = document.getElementById('viralRefBindBtn');
        const unbindBtn = document.getElementById('viralRefUnbindBtn');
        const draftBtn = document.getElementById('viralRefDraftBtn');
        const renderBtn = document.getElementById('viralRefRenderBtn');
        if (!statusEl || !selectEl) return;

        const jobsRes = await fetch('/api/viral-ref/jobs?limit=50');
        const jobsData = jobsRes.ok ? await jobsRes.json() : { jobs: [] };
        const analyzed = (jobsData.jobs || []).filter((j) => j.status === 'analyzed');
        selectEl.innerHTML = '<option value="">选择已拆解的参考任务</option>' + analyzed.map((j) => {
            const kind = j.source_kind === 'script' ? '文案' : '视频';
            return `<option value="${escapeHtml(j.id)}">${kind} · ${escapeHtml(j.title || j.id)}</option>`;
        }).join('');

        let aligned = false;
        let linkedJobId = '';
        try {
            const link = await api(`/api/viral-ref/articles/${articleId}/link`);
            if (link.linked === false) {
                statusEl.textContent = '未绑定参考任务';
            } else {
                aligned = !!link.aligned;
                linkedJobId = link.job_id || '';
                statusEl.textContent = aligned
                    ? `已绑定且对齐：${link.job && link.job.title ? link.job.title : link.job_id}`
                    : `已绑定未对齐：${link.job && link.job.title ? link.job.title : link.job_id}（请生成草稿）`;
                if (link.job_id) selectEl.value = link.job_id;
            }
        } catch (err) {
            statusEl.textContent = '未绑定参考任务';
        }
        const prefillJob = new URLSearchParams(window.location.search).get('viral_ref_job');
        if (prefillJob) {
            const has = Array.from(selectEl.options).some((opt) => opt.value === prefillJob);
            if (has && !linkedJobId) selectEl.value = prefillJob;
            document.getElementById('viralRefBindBox')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
            if (!linkedJobId) {
                statusEl.textContent = '已从爆款拆解带来参考任务，请绑定后点「生成草稿」按分镜配图';
            }
        }
        if (renderBtn) renderBtn.disabled = !aligned;

        if (bindBtn) {
            bindBtn.onclick = async () => {
                const jobId = selectEl.value;
                if (!jobId) {
                    setStatus('请选择参考任务', 'error');
                    return;
                }
                try {
                    await api(`/api/viral-ref/articles/${articleId}/link`, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ job_id: jobId }),
                    });
                    setStatus('已绑定爆款拆解', 'ok');
                    bindViralRefPanel(articleId);
                } catch (e) {
                    setStatus(e.message, 'error');
                }
            };
        }
        if (unbindBtn) {
            unbindBtn.onclick = async () => {
                try {
                    await api(`/api/viral-ref/articles/${articleId}/link`, { method: 'DELETE' });
                    setStatus('已解绑', 'ok');
                    bindViralRefPanel(articleId);
                } catch (e) {
                    setStatus(e.message, 'error');
                }
            };
        }
        if (draftBtn) {
            draftBtn.onclick = async () => {
                try {
                    await api(`/api/viral-ref/articles/${articleId}/generate-draft`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ confirm_overwrite: true }),
                    });
                    setStatus('草稿已按分镜从素材库配图（未入渲染队列）', 'ok');
                    selectArticle(articleId);
                } catch (e) {
                    setStatus(e.message, 'error');
                }
            };
        }
        if (renderBtn) {
            renderBtn.onclick = async () => {
                try {
                    await api(`/api/ingestion/articles/${articleId}/render-media`, { method: 'POST' });
                    setStatus('已加入渲染队列', 'ok');
                    refreshMainList();
                } catch (e) {
                    setStatus(e.message, 'error');
                }
            };
        }
    }

    async function retryMediaPipeline(id, { storyCheckboxId, forceScoreCheckboxId, button } = {}) {
        const storyCheckbox = storyCheckboxId ? document.getElementById(storyCheckboxId) : null;
        const forceScoreCheckbox = forceScoreCheckboxId ? document.getElementById(forceScoreCheckboxId) : null;
        const useStoryImages = Boolean(storyCheckbox && storyCheckbox.checked);
        const forceScoreImages = Boolean(forceScoreCheckbox && forceScoreCheckbox.checked);
        const busyLabel = forceScoreImages
            ? (useStoryImages ? '正在评估同题配图并重新出片…' : '正在重新评估配图并出片…')
            : (useStoryImages ? '正在用同题配图重新出片…' : '正在重新出片…');
        setStatus(busyLabel, 'muted');
        if (button) button.disabled = true;
        if (storyCheckbox) storyCheckbox.disabled = true;
        if (forceScoreCheckbox) forceScoreCheckbox.disabled = true;
        try {
            if (collectVideoDraftPayloadFromForm()) {
                setStatus('正在保存文案…', 'muted');
                const saved = await saveVideoDraftFromForm(id);
                if (!saved) {
                    setStatus('已取消保存，未重新出片', 'muted');
                    return;
                }
            }
            const qsParts = [];
            if (useStoryImages) qsParts.push('include_story_images=true');
            if (forceScoreImages) qsParts.push('force_score_images=true');
            const templateId = selectedRetryTemplateId();
            if (templateId) {
                qsParts.push(`template_id=${encodeURIComponent(templateId)}`);
            }
            const qs = qsParts.length ? `?${qsParts.join('&')}` : '';
            const res = await api(`/api/ingestion/articles/${id}/media-pipeline/retry${qs}`, { method: 'POST' });
            const bits = [];
            if (useStoryImages) bits.push('含同题图');
            if (forceScoreImages) bits.push('重评配图');
            const suffix = bits.length ? `（${bits.join('，')}）` : '';
            setStatus(res.enqueued ? `已提交出片任务${suffix}` : `出片已执行${suffix}`, 'ok');
            selectArticle(id);
            refreshMainList();
        } catch (e) {
            setStatus(e.message, 'error');
        } finally {
            if (button) button.disabled = false;
            if (storyCheckbox) storyCheckbox.disabled = false;
            if (forceScoreCheckbox) forceScoreCheckbox.disabled = false;
        }
    }

    async function prepareForHome(id) {
        const data = await api(`/api/ingestion/articles/${id}/prepare-video?auto_select=true&sort_by_relevance=true`, { method: 'POST' });
        selectedPrepare = data;
        $('useOnHomeBtn').disabled = false;
        const meta = $('prepareMeta');
        if (meta) {
            meta.style.display = 'block';
            meta.textContent = JSON.stringify(data.metadata, null, 2);
        }
        const autoN = (data.auto_selected_images || []).length;
        setStatus(
            autoN
                ? `已生成桥接 metadata，已自动勾选 ${autoN} 张 A/B 级配图`
                : '已生成桥接 metadata，可点击「用于主页生成」',
            'ok'
        );
    }

    async function runSource() {
        const sourceId = $('sourceSelect').value;
        if (!sourceId) {
            setStatus('正在为全部已启用数据源提交抓取任务…', 'muted');
            try {
                const res = await api('/api/ingestion/sources/run-all', { method: 'POST' });
                const jobIds = (res.jobs || []).map((j) => j.job_id).filter(Boolean);
                setStatus(res.message || `已提交 ${jobIds.length} 个任务`, 'ok');
                if (jobIds.length) pollJobs(jobIds);
            } catch (e) {
                setStatus(e.message, 'error');
            }
            return;
        }
        const res = await api(`/api/ingestion/sources/${sourceId}/run`, { method: 'POST' });
        const hint = res.message || '已提交';
        setStatus(`${hint} (job_id=${res.job_id}, status=${res.status || 'unknown'})`);
        pollJobs([res.job_id]);
    }

    async function pollJobs(jobIds) {
        const pending = new Set(jobIds.filter(Boolean));
        if (!pending.size) return;

        const maxRounds = Math.max(60, pending.size * 30);
        for (let i = 0; i < maxRounds; i++) {
            await new Promise((r) => setTimeout(r, 2000));
            const results = await Promise.all(
                [...pending].map((id) => api(`/api/ingestion/jobs/${id}`).catch(() => ({ id, status: 'unknown' })))
            );
            let running = 0;
            let failed = 0;
            results.forEach((job) => {
                if (job.status === 'succeeded' || job.status === 'failed') {
                    pending.delete(job.id);
                    if (job.status === 'failed') failed += 1;
                } else if (job.status === 'running') {
                    running += 1;
                }
            });
            const done = jobIds.length - pending.size;
            if (pending.size === 0) {
                if (failed) {
                    setStatus(`抓取结束：${done - failed}/${jobIds.length} 成功，${failed} 个失败`, 'error');
                } else {
                    setStatus(jobIds.length > 1 ? `全部 ${jobIds.length} 个数据源抓取完成` : '抓取完成', 'ok');
                }
                refreshMainList();
                loadSources();
                return;
            }
            const suffix = jobIds.length > 1 ? ` · 进行中 ${running} · 待完成 ${pending.size}` : '';
            setStatus(`抓取进度 ${done}/${jobIds.length}${suffix} (${i + 1}/${maxRounds})`, 'muted');
        }
        setStatus('部分任务仍在执行，请稍后刷新列表', 'muted');
    }

    function useOnHome() {
        const articleId = selectedArticleId;
        if (!articleId) {
            setStatus('请先选择一篇文章', 'error');
            return;
        }
        // 主页通过 article_id 调 API 拉取正文与图片，避免 sessionStorage 缓存/容量问题
        window.location.href = `/?from=ingestion&article_id=${encodeURIComponent(articleId)}`;
    }

    $('refreshBtn').addEventListener('click', () => {
        refreshMainList().catch((e) => setStatus(e.message, 'error'));
    });
    $('runSourceBtn').addEventListener('click', runSource);
    $('scoreBatchBtn').addEventListener('click', scoreBatch);
    $('editorialScoreBatchBtn')?.addEventListener('click', scoreEditorialBatch);
    $('useOnHomeBtn').addEventListener('click', useOnHome);
    $('viewListBtn')?.addEventListener('click', () => setViewMode('list'));
    $('viewTreeBtn')?.addEventListener('click', () => setViewMode('tree'));
    $('treeMultiOnly')?.addEventListener('change', () => {
        if (viewMode === 'tree') renderStoryTree();
    });
    $('loadMoreStoriesBtn')?.addEventListener('click', () => {
        loadStories(true).catch((e) => setStatus(e.message, 'error'));
    });
    $('loadMoreArticlesBtn')?.addEventListener('click', () => {
        loadArticles(true).catch((e) => setStatus(e.message, 'error'));
    });
    $('aiReviewBtn')?.addEventListener('click', () => {
        runAiReview().catch((e) => setStatus(e.message, 'error'));
    });
    $('closeAiReviewBtn')?.addEventListener('click', () => {
        const panel = $('aiReviewPanel');
        if (panel) panel.style.display = 'none';
    });
    if ($('sourceSelect')) {
        $('sourceSelect').addEventListener('change', () => {
            updateSourceToolbar();
            if (viewMode === 'list') {
                refreshMainList().catch((e) => setStatus(e.message, 'error'));
            }
        });
    }
    if ($('sortSelect')) {
        $('sortSelect').addEventListener('change', () => {
            if (viewMode === 'list') refreshMainList().catch((e) => setStatus(e.message, 'error'));
        });
    }
    if ($('gradeSelect')) {
        $('gradeSelect').addEventListener('change', () => {
            if (viewMode === 'list') refreshMainList().catch((e) => setStatus(e.message, 'error'));
        });
    }
    function articleIdFromQueryParams(params) {
        return params.get('article_id') || params.get('article');
    }

    async function applyQueryFromUrl() {
        const params = new URLSearchParams(window.location.search);
        const articleId = articleIdFromQueryParams(params);
        const q = params.get('q');
        const sourceId = params.get('source_id');
        const fromHotRadar = params.get('from') === 'hot-radar' || params.get('highlight') === 'hot-radar';
        if (sourceId && $('sourceSelect')) {
            $('sourceSelect').value = sourceId;
            updateSourceToolbar();
        }
        if (q && $('searchInput')) {
            $('searchInput').value = q;
        }
        if (q || sourceId) {
            await loadArticles();
        }
        if (articleId) {
            hotRadarHighlightId = fromHotRadar ? articleId : null;
            try {
                await selectArticle(articleId);
                if (hotRadarHighlightId) {
                    const row = document.querySelector(`.article-item[data-id="${CSS.escape(articleId)}"]`);
                    row?.classList.add('hot-radar-highlight');
                    row?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
                    setStatus('已从热榜雷达跳转并高亮该文章', 'ok');
                }
            } catch (err) {
                setStatus(`无法打开文章 ${articleId}: ${err.message}`, 'error');
            }
        }
    }

    $('searchInput').addEventListener('keydown', (e) => {
        if (e.key === 'Enter') refreshMainList().catch((err) => setStatus(err.message, 'error'));
    });
    $('searchInput').addEventListener('input', () => {
        if (viewMode === 'tree') renderStoryTree();
    });

    loadSources().then(async () => {
        const params = new URLSearchParams(window.location.search);
        const hasDeepLink = Boolean(articleIdFromQueryParams(params))
            || params.has('q') || params.has('source_id');
        if (hasDeepLink) {
            await applyQueryFromUrl();
        } else {
            await loadArticles();
        }
        await loadIngestionWorkerHealth();
    }).catch((e) => setStatus(e.message, 'error'));

    async function loadIngestionWorkerHealth() {
        try {
            const data = await api('/api/ingestion/health');
            const banner = $('ingestionWorkerBanner');
            if (!banner) return;
            banner.style.display = data.worker_reachable ? 'none' : 'block';
            if (!data.worker_reachable && data.worker_mode === 'embedded') {
                banner.textContent = '⚠️ 内嵌爬取 Worker 未就绪，请重启 web_server 或查看日志。';
            }
        } catch (_) {
            /* ignore */
        }
    }
})();
