(function (global) {
    const API_BASE = '/api/publishing';
    const cache = new Map();
    const CACHE_MS = 60000;

    let modalEl = null;
    let previousFocus = null;
    let onKeyDown = null;

    function esc(text) {
        return String(text ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function mediaUrl(path) {
        const p = String(path || '').trim();
        if (!p) return '';
        return p.startsWith('/') ? p : `/${p}`;
    }

    function cacheKey(kind, id) {
        return `${kind}:${id}`;
    }

    function ensureModal() {
        if (modalEl) return modalEl;
        modalEl = document.createElement('div');
        modalEl.id = 'publishPreviewModal';
        modalEl.className = 'publish-preview-modal';
        modalEl.hidden = true;
        modalEl.setAttribute('role', 'dialog');
        modalEl.setAttribute('aria-modal', 'true');
        modalEl.innerHTML = `
            <div class="publish-preview-dialog soft-card" role="document">
                <div class="publish-preview-head">
                    <div>
                        <h2 id="publishPreviewTitle">发布内容预览</h2>
                        <p id="publishPreviewSub" class="publish-preview-sub"></p>
                        <div id="publishPreviewPlatformSwitch" class="publish-preview-platform-switch" hidden>
                            <label for="publishPreviewPlatformSelect">查看平台</label>
                            <select id="publishPreviewPlatformSelect" class="form-control"></select>
                        </div>
                    </div>
                    <button type="button" class="btn btn-soft publish-preview-close" id="publishPreviewCloseBtn" aria-label="关闭">关闭</button>
                </div>
                <p id="publishPreviewBanner" class="publish-preview-banner"></p>
                <div id="publishPreviewContent" class="publish-preview-body"></div>
                <div class="publish-preview-foot">
                    <a id="publishPreviewLibraryLink" class="btn btn-soft btn-sm" href="/ingestion-library" hidden>在素材库中打开</a>
                    <div class="publish-preview-copy" id="publishPreviewCopy"></div>
                </div>
            </div>`;
        document.body.appendChild(modalEl);
        modalEl.addEventListener('click', (event) => {
            if (event.target === modalEl) closePublishPreview();
        });
        modalEl.querySelector('#publishPreviewCloseBtn').addEventListener('click', closePublishPreview);
        return modalEl;
    }

    function setLoading() {
        const modal = ensureModal();
        modal.hidden = false;
        document.getElementById('publishPreviewTitle').textContent = '加载中…';
        document.getElementById('publishPreviewSub').textContent = '';
        const banner = document.getElementById('publishPreviewBanner');
        banner.textContent = '';
        banner.hidden = true;
        document.getElementById('publishPreviewContent').innerHTML =
            '<div class="publish-preview-loading">正在加载发布内容…</div>';
        document.getElementById('publishPreviewCopy').innerHTML = '';
        document.getElementById('publishPreviewLibraryLink').hidden = true;
    }

    function renderTags(tags) {
        if (!tags || !tags.length) return '<span class="publish-preview-value text-muted">—</span>';
        return `<div class="publish-preview-tags">${tags.map((t) => `<span class="publish-preview-tag">${esc(t)}</span>`).join('')}</div>`;
    }

    function renderExtras(extras, summaryLabel) {
        if (!extras || !Object.keys(extras).length) return '';
        const lines = [];
        if (extras.main_line1 || extras.main_line2) {
            lines.push(`<div><strong>主标题</strong>：${esc(extras.main_line1)}${extras.main_line2 ? ` / ${esc(extras.main_line2)}` : ''}</div>`);
        }
        if (extras.short_title) lines.push(`<div><strong>视频号短标题</strong>：${esc(extras.short_title)}</div>`);
        if (extras.sub_title || extras.sub_title2) {
            lines.push(`<div><strong>副标题</strong>：${esc(extras.sub_title)}${extras.sub_title2 ? ` / ${esc(extras.sub_title2)}` : ''}</div>`);
        }
        if (extras.summary) lines.push(`<div><strong>摘要</strong>：${esc(extras.summary)}</div>`);
        if (extras.tags_text) lines.push(`<div><strong>标签原文</strong>：${esc(extras.tags_text)}</div>`);
        if (extras.pattern_name) lines.push(`<div><strong>打法</strong>：${esc(extras.pattern_name)}</div>`);
        const warn = extras.generation_warning
            ? `<div class="publish-preview-warning">${esc(extras.generation_warning)}</div>`
            : '';
        if (!lines.length && !warn) return '';
        return `<details class="publish-preview-extras" open>
            <summary>${esc(summaryLabel || '完整草稿字段')}</summary>
            <div class="publish-preview-extras-body">${lines.join('')}${warn}</div>
        </details>`;
    }

    function wireCopyButtons(preview) {
        const pub = preview.publish || {};
        const actions = [
            ['title', '复制标题', pub.title],
            ['description', '复制描述', pub.description],
            ['tags', '复制标签', (pub.tags || []).join(' ')],
            ['first_comment', '复制首评', pub.first_comment || ''],
        ];
        const container = document.getElementById('publishPreviewCopy');
        container.innerHTML = actions
            .filter((row) => row[2])
            .map(
                ([key, label, text]) =>
                    `<button type="button" class="btn btn-soft btn-sm" data-copy-key="${esc(key)}">${esc(label)}</button>`,
            )
            .join('');
        container.querySelectorAll('[data-copy-key]').forEach((btn) => {
            btn.addEventListener('click', () => {
                const key = btn.dataset.copyKey;
                const row = actions.find((item) => item[0] === key);
                const text = row ? row[2] : '';
                if (!text) return;
                navigator.clipboard.writeText(text).then(
                    () => {
                        btn.textContent = '已复制';
                        setTimeout(() => {
                            btn.textContent = row[1];
                        }, 1200);
                    },
                    () => alert('复制失败'),
                );
            });
        });
    }

    function renderPlatformSwitch(preview) {
        const wrap = document.getElementById('publishPreviewPlatformSwitch');
        const select = document.getElementById('publishPreviewPlatformSelect');
        if (!wrap || !select) return;
        const options = preview.platform_switch_options || [];
        if (options.length <= 1) {
            wrap.hidden = true;
            select.innerHTML = '';
            return;
        }
        wrap.hidden = false;
        select.innerHTML = options
            .map(
                (row) =>
                    `<option value="${esc(row.job_id)}"`
                    + `${row.job_id === preview.context_id ? ' selected' : ''}>`
                    + `${esc(row.platform_display_name || row.platform)}</option>`,
            )
            .join('');
        if (select.dataset.bound !== '1') {
            select.dataset.bound = '1';
            select.addEventListener('change', () => {
                const jobId = select.value;
                if (!jobId) return;
                const seq = ++previewRequestSeq;
                setLoading();
                fetchPreview('job', jobId)
                    .then((next) => {
                        if (seq !== previewRequestSeq) return;
                        renderPreview(next);
                        modalEl.querySelector('#publishPreviewCloseBtn').focus();
                    })
                    .catch((err) => {
                        if (seq !== previewRequestSeq) return;
                        showError(err.message);
                    });
            });
        }
    }

    function renderPreview(preview) {
        const modal = ensureModal();
        const platform = preview.platform_display_name || preview.platform || '';
        document.getElementById('publishPreviewTitle').textContent = `发布内容预览 · ${platform}`;
        const metaBits = [];
        if (preview.meta && preview.meta.priority != null) {
            metaBits.push(`优先级 ${Number(preview.meta.priority).toFixed(2)}`);
        }
        if (preview.meta && preview.meta.recommended_action) {
            metaBits.push(`推荐 ${preview.meta.recommended_action}`);
        }
        if (preview.meta && preview.meta.job_status) {
            metaBits.push(`任务 ${preview.meta.job_status}`);
        }
        document.getElementById('publishPreviewSub').textContent =
            metaBits.join(' · ') || preview.meta?.article_title || '';

        const banner = document.getElementById('publishPreviewBanner');
        banner.hidden = false;
        banner.textContent = preview.source_label_hint || '';
        const complianceFail = preview.compliance && preview.compliance.ok === false;
        banner.className = 'publish-preview-banner '
            + (complianceFail ? 'is-compliance-warn'
                : preview.source_label === 'live_draft' ? 'is-live' : 'is-snapshot');

        const media = preview.media || {};
        const pub = preview.publish || {};
        const coverBlock = media.cover_url
            ? `<div class="publish-preview-cover">
                <label>封面</label>
                <img src="${esc(mediaUrl(media.cover_url))}" alt="发布封面" />
                ${media.cover_note ? `<p class="publish-preview-note">${esc(media.cover_note)}</p>` : ''}
               </div>`
            : `<div class="publish-preview-cover">
                <label>封面</label>
                <div class="publish-preview-cover-placeholder">${esc(media.cover_note || '暂无封面')}</div>
               </div>`;
        const videoBlock = media.video_url
            ? `<div class="publish-preview-video">
                <label>成片</label>
                <video src="${esc(mediaUrl(media.video_url))}" controls preload="metadata" playsinline></video>
               </div>`
            : '<div class="publish-preview-cover-placeholder">暂无视频</div>';

        document.getElementById('publishPreviewContent').innerHTML = `
            <div class="publish-preview-media">${coverBlock}${videoBlock}</div>
            <div class="publish-preview-text">
                <div class="publish-preview-field">
                    <label>发布标题（平台化）</label>
                    <div class="publish-preview-value">${esc(pub.title || '—')}</div>
                </div>
                <div class="publish-preview-field">
                    <label>描述 / 正文</label>
                    <div class="publish-preview-value">${esc(pub.description || '—')}</div>
                </div>
                <div class="publish-preview-field">
                    <label>标签</label>
                    ${renderTags(pub.tags)}
                </div>
                <div class="publish-preview-field">
                    <label>首评</label>
                    <div class="publish-preview-value">${esc(pub.first_comment || '—')}</div>
                </div>
                ${renderExtras(
                    preview.draft_extras || preview.live_draft_extras,
                    preview.draft_extras_label,
                )}
            </div>`;

        renderPlatformSwitch(preview);

        if (complianceFail && preview.compliance.violations && preview.compliance.violations.length) {
            const sample = preview.compliance.violations
                .slice(0, 3)
                .map((v) => `${v.field || '字段'}：${v.matched || ''}`)
                .join(' · ');
            const warn = document.createElement('div');
            warn.className = 'publish-preview-warning';
            warn.textContent = `禁限词：${sample}`;
            document.getElementById('publishPreviewContent').appendChild(warn);
        }

        const lib = preview.links && preview.links.ingestion_article;
        const libLink = document.getElementById('publishPreviewLibraryLink');
        if (lib) {
            libLink.href = lib;
            libLink.hidden = false;
        } else {
            libLink.hidden = true;
        }
        wireCopyButtons(preview);
        modal.hidden = false;
    }

    function showError(message) {
        const modal = ensureModal();
        document.getElementById('publishPreviewTitle').textContent = '无法加载预览';
        document.getElementById('publishPreviewSub').textContent = '';
        document.getElementById('publishPreviewBanner').hidden = true;
        document.getElementById('publishPreviewContent').innerHTML =
            `<div class="publish-preview-error">${esc(message || '加载失败')}</div>`;
        document.getElementById('publishPreviewCopy').innerHTML = '';
        modal.hidden = false;
    }

    async function fetchPreview(kind, id) {
        if (kind === 'candidate') {
            cache.delete(cacheKey(kind, id));
        }
        const key = cacheKey(kind, id);
        const hit = cache.get(key);
        if (hit && Date.now() - hit.ts < CACHE_MS) {
            return hit.data;
        }
        const path = kind === 'candidate' ? `preview/candidate/${id}` : `preview/job/${id}`;
        const res = await fetch(`${API_BASE}/${path}`);
        const data = await res.json();
        if (!res.ok || !data.success) {
            throw new Error(data.detail || '加载失败');
        }
        cache.set(key, { ts: Date.now(), data: data.preview });
        return data.preview;
    }

    let previewRequestSeq = 0;

    function trapFocus() {
        if (onKeyDown) return;
        onKeyDown = (event) => {
            if (event.key === 'Escape') {
                event.preventDefault();
                closePublishPreview();
            }
        };
        document.addEventListener('keydown', onKeyDown);
    }

    function releaseFocus() {
        if (onKeyDown) {
            document.removeEventListener('keydown', onKeyDown);
            onKeyDown = null;
        }
        if (previousFocus && typeof previousFocus.focus === 'function') {
            previousFocus.focus();
        }
        previousFocus = null;
    }

    async function openPublishPreview(options) {
        const kind = options && options.kind;
        const id = options && options.id;
        if (!kind || !id) return;
        previousFocus = document.activeElement;
        setLoading();
        trapFocus();
        global.publishPreviewOpen = true;
        const seq = ++previewRequestSeq;
        try {
            const preview = await fetchPreview(kind, id);
            if (seq !== previewRequestSeq) return;
            renderPreview(preview);
            modalEl.querySelector('#publishPreviewCloseBtn').focus();
        } catch (err) {
            if (seq !== previewRequestSeq) return;
            showError(err.message);
        }
    }

    function closePublishPreview() {
        if (modalEl) {
            modalEl.hidden = true;
            modalEl.querySelectorAll('video').forEach((node) => {
                node.pause();
                node.removeAttribute('src');
                node.load();
            });
        }
        global.publishPreviewOpen = false;
        releaseFocus();
    }

    function bindTitlePreview(root, selector) {
        if (!root) return;
        root.addEventListener('click', (event) => {
            const btn = event.target.closest(selector || '[data-preview-kind]');
            if (!btn) return;
            const kind = btn.dataset.previewKind;
            const id = btn.dataset.previewId;
            if (!kind || !id) return;
            event.preventDefault();
            openPublishPreview({ kind, id });
        });
    }

    global.openPublishPreview = openPublishPreview;
    global.closePublishPreview = closePublishPreview;
    global.bindPublishPreviewTitles = bindTitlePreview;
})(window);
