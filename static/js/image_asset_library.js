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
    let previewIndex = null;
    let rescoringId = null;
    /** @type {{ originalPath: string, cleanedPath: string } | null} */
    let previewWatermarkPending = null;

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

    function dimScore(dim) {
        if (dim == null || dim === '') return null;
        if (typeof dim === 'number') return dim;
        if (typeof dim === 'object' && dim.score != null && dim.score !== '') return dim.score;
        return null;
    }

    function renderIdRow(img) {
        const imageId = String(img.id || '').trim();
        if (!imageId) return '';
        return `<p class="image-preview-id">
                    <span class="image-preview-id-label">配图 ID</span>
                    <code title="库内唯一评估记录 ID">${escapeHtml(imageId)}</code>
                    <button type="button" class="image-preview-id-copy" data-copy-id="${escapeHtml(imageId)}">复制</button>
               </p>`;
    }

    function renderPreviewFlags(img, breakdown) {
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
        return `
            ${flags ? `<p class="image-preview-flags">${escapeHtml(flags)}</p>` : ''}
            ${verdict ? `<p class="image-preview-verdict">${escapeHtml(verdict)}</p>` : ''}
            ${desc ? `<p class="image-preview-desc">${escapeHtml(desc)}</p>` : ''}
        `;
    }

    function renderDimensionList(img, breakdown) {
        const dims = breakdown.dimensions || {};
        const editorial = breakdown.editorial || {};
        const isV2 = breakdown.schema === 'spread-eval-v1' || img.spread_score != null;
        const dimRows = Object.keys(IMAGE_DIMENSION_LABELS).map((key) => {
            const fallbackKey = key === 'information_value' ? 'info_value' : key;
            const dim = dims[key] || dims[fallbackKey] || editorial[fallbackKey] || editorial[key] || {};
            const fromBreakdown = dimScore(dim);
            const score = fromBreakdown != null
                ? fromBreakdown
                : (isV2 ? null : img[`${key}_score`]);
            if (isV2 && score == null) return '';
            const signals = Array.isArray(dim.signals) ? dim.signals.filter(Boolean).join('、') : '';
            return `<li><span>${escapeHtml(IMAGE_DIMENSION_LABELS[key])}</span><strong>${formatDimScore(score)}</strong>${signals ? `<p>${escapeHtml(signals)}</p>` : ''}</li>`;
        }).filter(Boolean).join('');
        if (!dimRows) return '';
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
        return `
            <h4>维度得分</h4><ul class="image-preview-dims">${dimRows}</ul>
            ${adjRows ? `<h4>加减分</h4><ul class="image-preview-dims">${adjRows}</ul>` : ''}
        `;
    }

    function verdictLabel(verdict) {
        if (verdict === 'readable') return '成片清楚';
        if (verdict === 'fixable') return '能靠裁切';
        if (verdict === 'weak_for_spread') return '不适合硬发';
        return '';
    }

    function renderSpreadEvalBody(img, breakdown) {
        const frames = breakdown.frames || {};
        const chronicle = ((frames['9:16'] || {}).chronicle) || {};
        const spread = img.spread_score ?? breakdown.spread_score ?? chronicle.spread_score;
        const message = img.intended_message || breakdown.intended_message || '';
        const note = breakdown.composition_note || '';
        const editorial = breakdown.editorial || {};
        const dims = breakdown.dimensions || {};
        const meaningMissing = Boolean(breakdown.meaning_missing || breakdown.editorial_unscored);
        const editRows = ['topic_relevance', 'info_value', 'compliance'].map((key) => {
            const alt = key === 'info_value' ? 'information_value' : key;
            const dim = editorial[key] || editorial[alt] || dims[key] || dims[alt] || {};
            const labels = { topic_relevance: '主题', info_value: '信息价值', compliance: '合规' };
            return `<li><span>${escapeHtml(labels[key])}</span><strong>${formatDimScore(dimScore(dim))}</strong></li>`;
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
                ${bars}
            </div>`;
        }).join('');
        return `
            ${renderIdRow(img)}
            <div class="image-preview-score-head">
                ${formatGradeBadge(img.relevance_grade, img.relevance_score)}
                ${spread != null ? `<span class="badge badge-primary">传播 ${Math.round(spread)}</span>` : ''}
                ${verdictLabel(img.frame_verdict || breakdown.frame_verdict) ? `<span class="badge badge-light">${verdictLabel(img.frame_verdict || breakdown.frame_verdict)}</span>` : ''}
                ${img.relevance_rank ? `<span class="small text-muted">相关度排名 ${img.relevance_rank}</span>` : ''}
            </div>
            ${renderPreviewFlags(img, breakdown)}
            ${message ? `<p class="image-preview-verdict">${escapeHtml(message)}</p>` : ''}
            ${note ? `<p class="image-preview-desc">${escapeHtml(note)}</p>` : ''}
            <h4>选题层</h4>
            ${meaningMissing
                ? '<p class="image-preview-desc">视觉选题未评到（输出被截断或无法解析）。下面四画幅分来自几何层。</p>'
                : `<ul class="image-preview-dims">${editRows}</ul>`}
            <h4>四画幅传播分</h4>
            <div class="spread-aspect-grid">${aspectCards}</div>
            ${renderDimensionList(img, breakdown)}
        `;
    }

    function renderEvalBody(img) {
        const breakdown = img.score_breakdown || {};
        if (breakdown.schema === 'spread-eval-v1' || img.spread_score != null || img.frame_verdict) {
            return renderSpreadEvalBody(img, breakdown);
        }
        const hasScore = img.relevance_grade || img.relevance_score != null;
        return `
            ${renderIdRow(img)}
            <div class="image-preview-score-head">
                ${hasScore ? formatGradeBadge(img.relevance_grade, img.relevance_score) : '<span class="badge badge-light">未评估</span>'}
                ${img.relevance_rank ? `<span class="small text-muted">相关度排名 ${img.relevance_rank}</span>` : ''}
            </div>
            ${renderPreviewFlags(img, breakdown)}
            ${hasScore ? renderDimensionList(img, breakdown) : ''}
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
    }

    function closePreview() {
        const modal = $('imagePreviewModal');
        if (!modal) return;
        modal.hidden = true;
        previewIndex = null;
        const photo = $('imagePreviewPhoto');
        if (photo) photo.removeAttribute('src');
        resetPreviewWatermarkUi();
        setPreviewRescoreStatus('');
    }

    function openPreview(index) {
        const img = items[Number(index)];
        const modal = $('imagePreviewModal');
        if (!img || !modal) return;
        previewIndex = Number(index);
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
        const rescoreBtn = $('imagePreviewRescoreBtn');
        if (rescoreBtn) {
            rescoreBtn.disabled = Boolean(rescoringId);
            rescoreBtn.textContent = rescoringId === img.id ? '评估中…' : '重新评估';
        }
        resetPreviewWatermarkUi();
        setPreviewRescoreStatus('');
        modal.hidden = false;
    }

    async function removeWatermarkInPreview() {
        const img = items[previewIndex];
        const removeBtn = $('imagePreviewRemoveWatermarkBtn');
        if (!img || !img.local_path) {
            setPreviewRescoreStatus('该配图没有本地文件路径，无法去水印。', true);
            return;
        }
        const apiPath = normalizeStoragePath(img.local_path);
        if (removeBtn) {
            removeBtn.disabled = true;
            removeBtn.textContent = '检测中…';
        }
        setPreviewRescoreStatus('正在检测边角水印…');
        try {
            const detectResp = await fetch('/api/detect-watermark', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ image_path: apiPath, mode: 'smart', corners: 'all' }),
            });
            const detectData = await detectResp.json();
            let regions = detectData.success && detectData.regions ? detectData.regions : [];
            if (!regions.length) {
                setPreviewRescoreStatus('未检测到水印，尝试强制擦除右下角…');
                const cornerResp = await fetch('/api/detect-watermark', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        image_path: apiPath,
                        force_corner: true,
                        corners: 'bottom-right',
                    }),
                });
                const cornerData = await cornerResp.json();
                regions = cornerData.success && cornerData.regions ? cornerData.regions : [];
            }
            if (!regions.length) {
                setPreviewRescoreStatus('未找到可去除的水印区域。', true);
                return;
            }
            if (removeBtn) removeBtn.textContent = '去除中…';
            setPreviewRescoreStatus(`正在修复 ${regions.length} 个区域…`);
            const removeResp = await fetch('/api/remove-watermark', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ image_path: apiPath, regions }),
            });
            const removeData = await removeResp.json();
            if (!removeData.success || !removeData.cleaned_path) {
                setPreviewRescoreStatus(removeData.message || '去水印失败', true);
                const installBtn = $('imagePreviewInstallWatermarkBtn');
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
            setPreviewRescoreStatus('去水印完成。确认效果后点击「保存并替换原图」。');
        } catch (err) {
            console.warn('removeWatermarkInPreview', err);
            setPreviewRescoreStatus(`去水印失败：${err.message || err}`, true);
        } finally {
            if (removeBtn) {
                removeBtn.disabled = false;
                removeBtn.textContent = '去除水印';
            }
        }
    }

    async function deletePreviewImage() {
        const img = items[previewIndex];
        if (!img) return;
        if (img.source_type && img.source_type !== 'article_image') {
            setPreviewRescoreStatus('仅支持删除文章配图（article_image）。', true);
            return;
        }
        const articleImageId = img.source_id;
        if (!articleImageId) {
            setPreviewRescoreStatus('无法解析配图 ID。', true);
            return;
        }
        const label = img.content_description || img.article_title || articleImageId;
        if (!window.confirm(`确定删除配图？\n\n${label}\n\n将删除本地文件与评估记录，且不可恢复。`)) {
            return;
        }
        const btn = $('imagePreviewDeleteBtn');
        if (btn) {
            btn.disabled = true;
            btn.textContent = '删除中…';
        }
        setPreviewRescoreStatus('正在删除…');
        try {
            const res = await fetch(`/api/ingestion/image-assets/${encodeURIComponent(img.id)}`, {
                method: 'DELETE',
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const detail = data.detail || data.message || `HTTP ${res.status}`;
                throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
            }
            closePreview();
            items.splice(previewIndex, 1);
            total = Math.max(0, total - 1);
            renderGrid();
            loadSummaryOnly();
        } catch (err) {
            console.warn('deletePreviewImage', err);
            setPreviewRescoreStatus(`删除失败：${err.message || err}`, true);
        } finally {
            if (btn) {
                btn.disabled = false;
                btn.textContent = '删除配图';
            }
        }
    }

    async function savePreviewWatermarkReplace() {
        if (!previewWatermarkPending) {
            setPreviewRescoreStatus('请先执行「去除水印」。', true);
            return;
        }
        const saveBtn = $('imagePreviewSaveReplaceBtn');
        if (saveBtn) {
            saveBtn.disabled = true;
            saveBtn.textContent = '保存中…';
        }
        setPreviewRescoreStatus('正在替换原图…');
        try {
            const response = await fetch('/api/replace-edited-image', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    original_path: previewWatermarkPending.originalPath,
                    new_path: previewWatermarkPending.cleanedPath,
                }),
            });
            const result = await response.json();
            if (!result.success) {
                setPreviewRescoreStatus(result.message || '替换失败', true);
                return;
            }
            const img = items[previewIndex];
            const finalUrl = urlPathFromStorage(result.final_path || previewWatermarkPending.originalPath);
            if (img) {
                img.local_path = finalUrl;
            }
            const photo = $('imagePreviewPhoto');
            if (photo) photo.src = `${finalUrl}?t=${Date.now()}`;
            const card = document.querySelector(`.image-asset-card[data-index="${previewIndex}"]`);
            if (card) {
                const thumb = card.querySelector('.image-asset-thumb-wrap img');
                if (thumb) thumb.src = `${finalUrl}?t=${Date.now()}`;
            }
            resetPreviewWatermarkUi();
            setPreviewRescoreStatus('已保存并替换原图（原文件已覆盖）。');
        } catch (err) {
            console.warn('savePreviewWatermarkReplace', err);
            setPreviewRescoreStatus(`替换失败：${err.message || err}`, true);
        } finally {
            if (saveBtn) {
                saveBtn.disabled = false;
                saveBtn.textContent = '保存并替换原图';
            }
        }
    }

    async function copyImageId(text, button) {
        const value = String(text || '').trim();
        if (!value) return;
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(value);
            } else {
                const input = document.createElement('textarea');
                input.value = value;
                input.setAttribute('readonly', '');
                input.style.position = 'fixed';
                input.style.left = '-9999px';
                document.body.appendChild(input);
                input.select();
                document.execCommand('copy');
                input.remove();
            }
            if (button) {
                button.textContent = '已复制';
                window.setTimeout(() => {
                    button.textContent = '复制';
                }, 1200);
            }
        } catch (err) {
            console.warn('copy image id failed', err);
        }
    }

    function bindPreview() {
        document.querySelectorAll('[data-close-image-preview]').forEach((el) => {
            el.addEventListener('click', closePreview);
        });
        const modal = $('imagePreviewModal');
        if (modal && modal.dataset.copyBound !== '1') {
            modal.dataset.copyBound = '1';
            modal.addEventListener('click', (event) => {
                const btn = event.target.closest('[data-copy-id]');
                if (!btn || !modal.contains(btn)) return;
                event.preventDefault();
                event.stopPropagation();
                copyImageId(btn.getAttribute('data-copy-id'), btn);
            });
        }
        const rescoreBtn = $('imagePreviewRescoreBtn');
        if (rescoreBtn && rescoreBtn.dataset.bound !== '1') {
            rescoreBtn.dataset.bound = '1';
            rescoreBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                const img = items[previewIndex];
                if (img) rescoreAsset(img.id);
            });
        }
        const removeWmBtn = $('imagePreviewRemoveWatermarkBtn');
        if (removeWmBtn && removeWmBtn.dataset.bound !== '1') {
            removeWmBtn.dataset.bound = '1';
            removeWmBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                removeWatermarkInPreview();
            });
        }
        const installBtn = $('imagePreviewInstallWatermarkBtn');
        if (installBtn && installBtn.dataset.bound !== '1') {
            installBtn.dataset.bound = '1';
            installBtn.addEventListener('click', async (event) => {
                event.preventDefault();
                event.stopPropagation();
                installBtn.disabled = true;
                installBtn.textContent = '安装中…';
                setPreviewRescoreStatus('正在安装去水印组件并下载模型，首次可能需要几分钟…');
                try {
                    const response = await fetch('/api/watermark-runtime/install', { method: 'POST' });
                    const data = await response.json();
                    setPreviewRescoreStatus(data.message || (data.success ? '安装完成' : '安装失败'), !data.success);
                    if (data.success) installBtn.hidden = true;
                } catch (err) {
                    setPreviewRescoreStatus(err.message || '安装失败', true);
                } finally {
                    installBtn.disabled = false;
                    installBtn.textContent = '安装去水印组件';
                }
            });
        }
        const saveReplaceBtn = $('imagePreviewSaveReplaceBtn');
        if (saveReplaceBtn && saveReplaceBtn.dataset.bound !== '1') {
            saveReplaceBtn.dataset.bound = '1';
            saveReplaceBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                savePreviewWatermarkReplace();
            });
        }
        const deleteBtn = $('imagePreviewDeleteBtn');
        if (deleteBtn && deleteBtn.dataset.bound !== '1') {
            deleteBtn.dataset.bound = '1';
            deleteBtn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                deletePreviewImage();
            });
        }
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
        const spread = item.spread_score ?? (item.frame_verdict ? item.relevance_score : null);
        const flash = spread != null
            ? `<span class="badge badge-primary" title="传播分">传播 ${Math.round(spread)}</span>`
            : (item.flash_fit_score != null
                ? `<span class="badge badge-primary" title="主画面">主 ${Math.round(item.flash_fit_score)}</span>`
                : '');
        const animated = item.is_animated ? '<span class="badge badge-warning">动图</span>' : '';
        const busy = rescoringId === item.id;
        return `<article class="image-asset-card${busy ? ' is-rescoring' : ''}" role="listitem" tabindex="0" data-index="${index}">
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
            <div class="image-asset-actions">
                <button type="button" class="btn btn-soft image-asset-rescore" data-rescore-id="${escapeHtml(item.id)}" ${busy ? 'disabled' : ''}>
                    ${busy ? '评估中…' : '重新评估'}
                </button>
            </div>
        </article>`;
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
            card.addEventListener('click', (event) => {
                if (event.target.closest('[data-rescore-id]')) return;
                openPreview(card.dataset.index);
            });
            card.addEventListener('keydown', (event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                    if (event.target.closest('[data-rescore-id]')) return;
                    event.preventDefault();
                    openPreview(card.dataset.index);
                }
            });
        });
        grid.querySelectorAll('[data-rescore-id]').forEach((btn) => {
            btn.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                rescoreAsset(btn.getAttribute('data-rescore-id'));
            });
        });
    }

    function setPreviewRescoreStatus(text, isError) {
        const el = $('imagePreviewRescoreStatus');
        if (!el) return;
        if (!text) {
            el.hidden = true;
            el.textContent = '';
            return;
        }
        el.hidden = false;
        el.textContent = text;
        el.style.color = isError ? '#fca5a5' : '';
    }

    function replaceItem(updated) {
        if (!updated || !updated.id) return -1;
        const idx = items.findIndex((item) => (
            item.id === updated.id
            || (item.article_id === updated.article_id
                && item.source_type === updated.source_type
                && item.source_id === updated.source_id)
        ));
        if (idx >= 0) {
            items[idx] = updated;
            return idx;
        }
        return -1;
    }

    async function rescoreAsset(evaluationId) {
        const id = String(evaluationId || '').trim();
        if (!id || rescoringId) return;
        rescoringId = id;
        renderGrid();
        const previewBtn = $('imagePreviewRescoreBtn');
        if (previewBtn) {
            previewBtn.disabled = true;
            previewBtn.textContent = '评估中…';
        }
        const previewOpen = previewIndex != null && items[previewIndex] && items[previewIndex].id === id;
        if (previewOpen) setPreviewRescoreStatus('正在按 2.0 传播评估流程重跑…');
        try {
            const res = await fetch(`/api/ingestion/image-assets/${encodeURIComponent(id)}/rescore`, {
                method: 'POST',
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const detail = data.detail || `HTTP ${res.status}`;
                throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
            }
            const idx = replaceItem(data.item);
            renderGrid();
            if (idx >= 0 && previewIndex === idx) {
                openPreview(idx);
                setPreviewRescoreStatus('已更新为最新评估结果');
            }
        } catch (err) {
            console.error(err);
            if (previewOpen) {
                setPreviewRescoreStatus(err.message || '重新评估失败', true);
            } else {
                window.alert(err.message || '重新评估失败');
            }
        } finally {
            rescoringId = null;
            if (previewBtn) {
                previewBtn.disabled = false;
                previewBtn.textContent = '重新评估';
            }
            renderGrid();
        }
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
        const modeNote = window.__imageAssetsSearchMode === 'vector' ? ' · 语义检索' : '';
        $('resultHint').textContent = total
            ? `显示 ${start}–${end}，共 ${total} 条${modeNote}${summaryCache ? ` · 库内已评估 ${summaryCache.total_evaluated} 张` : ''}`
            : '';
    }

    function queryParams() {
        const q = ($('searchInput').value || '').trim();
        const grade = $('gradeFilter').value;
        const minScoreRaw = ($('minScoreFilter').value || '').trim();
        let sort = $('sortSelect').value || 'score_desc';
        if (q && sort === 'score_desc') {
            sort = 'similarity_desc';
        }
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
            window.__imageAssetsSearchMode = data.search_mode || 'keyword';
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
