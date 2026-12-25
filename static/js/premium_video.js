(function () {
    const jobId = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '');

    function stageName(stage) {
        return {plan: '计划', narration: '配音', avatar: '数字人', render: '成片'}[stage] || stage;
    }

    function escapeText(value) {
        return String(value || '').replace(/[&<>]/g, (ch) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[ch]));
    }

    function escapeAttribute(value) {
        return escapeText(value).replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function safeHttpUrl(value) {
        try {
            const url = new URL(String(value || ''), location.href);
            return url.protocol === 'http:' || url.protocol === 'https:' ? url.href : '';
        } catch (error) {
            return '';
        }
    }

    function parseCard(raw) {
        if (!raw) return {};
        if (typeof raw === 'object') return raw;
        try { return JSON.parse(raw); } catch (e) { return {}; }
    }

    function renderCalls(card) {
        const calls = card && Array.isArray(card.calls) ? card.calls : [];
        if (!calls.length) return '';
        return '<ol class="pv-calls">' + calls.map((call) => {
            const detail = call.detail
                ? `<p class="pv-call-detail">${escapeText(call.detail)}</p>`
                : '';
            return `<li class="pv-call" data-state="${escapeText(call.state || 'pending')}">`
                + '<span class="pv-call-rail" aria-hidden="true"></span>'
                + `<div><p class="pv-call-name">${escapeText(call.label || call.skill || '')}</p>${detail}</div>`
                + '</li>';
        }).join('') + '</ol>';
    }

    function renderSkill(card) {
        if (!card || !card.skill || (Array.isArray(card.calls) && card.calls.length)) return '';
        const done = Number(card.analyzed || 0) + Number(card.failed || 0);
        const total = done + Number(card.pending || 0);
        const pct = total ? Math.round(done / total * 100) : (card.state === 'done' ? 100 : 12);
        return `<div class="pv-skill" data-state="${escapeText(card.state || '')}">`
            + `<div class="pv-skill-bar" style="--pct:${pct}%"><span></span></div></div>`;
    }

    function parsePlanJson(raw) {
        if (!raw) return null;
        if (typeof raw === 'object') return raw;
        try {
            const data = JSON.parse(raw);
            return data && typeof data === 'object' ? data : null;
        } catch (e) {
            return null;
        }
    }

    function renderPlanLines(plan, options) {
        const opts = options || {};
        const lines = plan && Array.isArray(plan.lines) ? plan.lines : null;
        if (!lines || !lines.length) return '';
        const note = opts.accepted === false ? '<p class="pv-plan-note">这一版还没采纳</p>' : '';
        const body = lines.map((line) => {
            const visual = line.visual || {};
            let kind = '数据卡';
            let shot = '';
            if (visual.type === 'avatar') kind = '出镜';
            else if (visual.type === 'image') {
                kind = visual.animation ? `配图 · ${visual.animation}` : '配图';
                if (visual.image_id) {
                    const src = `/api/premium-videos/${encodeURIComponent(jobId)}/images/${encodeURIComponent(visual.image_id)}`;
                    shot = `<img class="pv-shot" src="${escapeText(src)}" alt="">`;
                }
                if (visual.reason) kind = `${kind} · ${visual.reason}`;
            }
            else if (visual.text || visual.value) kind = `数据卡 ${visual.text || ''} ${visual.value || ''}`.trim();
            return `<div class="pv-line">${shot}<p>${escapeText(line.text || '')}<br><small>${escapeText(kind)}</small></p></div>`;
        }).join('');
        return `<div class="pv-card">${note}${body}</div>`;
    }

    function renderEvidenceEditor(line, images) {
        if (!line || line.chapter !== 'evidence') return '';
        const visual = line.visual && typeof line.visual === 'object' ? line.visual : {};
        const selectedId = String(line.evidence_asset_id || visual.image_id || '');
        const crop = visual.crop && typeof visual.crop === 'object'
            ? visual.crop
            : {x: 0, y: 0, width: 1, height: 1};
        const selected = images.find((image) => String(image.id || '') === selectedId) || null;
        const placeholder = !images.length
            ? '没有可选图片'
            : selectedId && !selected
                ? '当前证据图已缺失，请重新选择'
                : '请选择证据图片';
        const options = [`<option value=""${selected ? '' : ' selected'}>${placeholder}</option>`].concat(images.map((image) => {
            const id = String(image.id || '');
            const label = image.source_title || image.title || image.description || id;
            const sourceUrl = safeHttpUrl(image.source_url);
            return `<option value="${escapeAttribute(id)}" data-source-title="${escapeAttribute(image.source_title || image.title || '')}" data-source-url="${escapeAttribute(sourceUrl)}" data-description="${escapeAttribute(image.description || '')}"${id === selectedId ? ' selected' : ''}>${escapeText(label)}</option>`;
        })).join('');
        const cropField = (field, label, fallback) => {
            const value = Number(crop[field]);
            const safeValue = Number.isFinite(value) ? value : fallback;
            return `<label>${label}<input type="number" data-crop-field="${field}" min="0" max="1" step="0.01" value="${safeValue}"></label>`;
        };
        return `<section class="pv-evidence-editor" data-evidence-line="${escapeAttribute(line.id)}">
            <strong>证据画面</strong>
            <label>素材<select data-evidence-image${images.length ? '' : ' disabled'}>${options}</select></label>
            <div class="pv-evidence-source"><img data-evidence-thumb${selected ? ` src="/api/premium-videos/${encodeURIComponent(jobId)}/images/${encodeURIComponent(selected.id)}"` : ''} alt=""><div><a data-evidence-source-link target="_blank" rel="noopener" hidden></a><span data-evidence-source-label>${selected ? escapeText(selected.source_title || selected.title || '来源信息缺失') : ''}</span><p data-evidence-description>${selected ? escapeText(selected.description || '') : ''}</p></div></div>
            <fieldset><legend>裁切范围（0 到 1）</legend><div class="pv-evidence-crop">
                ${cropField('x', 'X', 0)}${cropField('y', 'Y', 0)}
                ${cropField('width', '宽', 1)}${cropField('height', '高', 1)}
            </div></fieldset>
            <div class="pv-crop-preview-wrap"><strong>裁切预览</strong><div class="pv-crop-preview" data-crop-preview><div data-crop-window><img data-crop-image alt=""></div><span data-crop-preview-error hidden></span></div></div>
            <button type="button" data-evidence-save${images.length ? '' : ' disabled'}>保存证据设置</button>
        </section>`;
    }

    function renderMessage(message) {
        const card = parseCard(message.card_json);
        const role = message.role === 'user' ? 'user' : 'agent';
        const who = role === 'user' ? '你' : (card.skill || '导演');
        return `<article class="pv-msg ${role}">`
            + `<div class="pv-role">${escapeText(who)}</div>`
            + `<div class="pv-body">${escapeText(message.body || '')}</div>`
            + renderCalls(card)
            + renderSkill(card)
            + `</article>`;
    }

    function paintPlan(job) {
        const host = document.getElementById('pv-plan');
        if (!host) return false;
        const plan = parsePlanJson(job && job.plan_json);
        const lines = plan && Array.isArray(plan.lines) ? plan.lines : [];
        if (!lines.length) {
            host.innerHTML = '<p class="pv-plan-empty">还没有分镜计划。和导演聊几句后会出现在这里。</p>';
            return false;
        }
        const title = plan.title ? `<p class="pv-cut-title" style="margin:0 0 8px;">${escapeText(plan.title)}</p>` : '';
        const materials = parseCard(job.materials_json);
        const images = Array.isArray(materials.images) ? materials.images.filter((row) => row && row.id) : [];
        const evidenceEditors = job.production_mode === 'digital_human_news'
            ? lines.map((line) => renderEvidenceEditor(line, images)).join('')
            : '';
        host.innerHTML = title + renderPlanLines(plan, {}) + evidenceEditors;
        initEvidenceEditors(host);
        return true;
    }

    let currentJob = null;
    let savingEvidence = false;

    function initEvidenceEditors(host) {
        if (host.dataset.evidenceBound !== '1') {
            host.dataset.evidenceBound = '1';
            host.addEventListener('input', (event) => {
                if (event.target.matches('[data-crop-field]')) {
                    const editor = event.target.closest('[data-evidence-line]');
                    if (editor) paintCropPreview(editor);
                }
            });
            host.addEventListener('change', (event) => {
                if (event.target.matches('[data-evidence-image]')) {
                    const editor = event.target.closest('[data-evidence-line]');
                    if (editor) updateEvidencePreview(editor);
                }
            });
            host.addEventListener('click', (event) => {
                const button = event.target.closest('[data-evidence-save]');
                if (button) saveEvidence(button).catch(() => setStatus('证据设置没有保存'));
            });
        }
        host.querySelectorAll('[data-evidence-line]').forEach(updateEvidencePreview);
    }

    function readEvidenceCrop(editor) {
        const crop = {};
        editor.querySelectorAll('[data-crop-field]').forEach((input) => {
            crop[input.dataset.cropField] = Number(input.value);
        });
        return crop;
    }

    function evidenceCropIsValid(crop) {
        return [crop.x, crop.y, crop.width, crop.height].every(Number.isFinite)
            && crop.x >= 0 && crop.y >= 0
            && crop.width > 0 && crop.height > 0
            && crop.x + crop.width <= 1
            && crop.y + crop.height <= 1;
    }

    function paintCropPreview(editor) {
        const frame = editor.querySelector('[data-crop-preview]');
        const windowNode = editor.querySelector('[data-crop-window]');
        const image = editor.querySelector('[data-crop-image]');
        const error = editor.querySelector('[data-crop-preview-error]');
        if (!frame || !windowNode || !image || !error) return;
        const crop = readEvidenceCrop(editor);
        if (!evidenceCropIsValid(crop)) {
            windowNode.hidden = true;
            error.hidden = false;
            error.textContent = '裁切范围超出图片边界';
            return;
        }
        if (!image.complete || !image.naturalWidth || !image.naturalHeight) {
            editor.dataset.previewReady = '0';
            windowNode.hidden = true;
            error.hidden = false;
            error.textContent = !image.hasAttribute('src')
                ? '请选择证据图片'
                : image.complete ? '图片加载失败，无法预览裁切' : '正在加载图片';
            return;
        }
        editor.dataset.previewReady = '1';
        const width = frame.clientWidth;
        const height = frame.clientHeight;
        if (!width || !height) return;
        const scale = Math.min(
            width / (image.naturalWidth * crop.width),
            height / (image.naturalHeight * crop.height),
        );
        const cropWidth = image.naturalWidth * crop.width * scale;
        const cropHeight = image.naturalHeight * crop.height * scale;
        const imageWidth = image.naturalWidth * scale;
        const imageHeight = image.naturalHeight * scale;
        windowNode.hidden = false;
        windowNode.style.left = `${(width - cropWidth) / 2}px`;
        windowNode.style.top = `${(height - cropHeight) / 2}px`;
        windowNode.style.width = `${cropWidth}px`;
        windowNode.style.height = `${cropHeight}px`;
        image.style.left = `${-crop.x * imageWidth}px`;
        image.style.top = `${-crop.y * imageHeight}px`;
        image.style.width = `${imageWidth}px`;
        image.style.height = `${imageHeight}px`;
        error.hidden = true;
    }

    function updateEvidencePreview(editor) {
        const select = editor.querySelector('[data-evidence-image]');
        const thumbnail = editor.querySelector('[data-evidence-thumb]');
        const image = editor.querySelector('[data-crop-image]');
        const link = editor.querySelector('[data-evidence-source-link]');
        const label = editor.querySelector('[data-evidence-source-label]');
        const description = editor.querySelector('[data-evidence-description]');
        if (!select || !thumbnail || !image || !link || !label || !description) return;
        const option = select.selectedOptions[0];
        const imageId = select.value;
        const imageUrl = imageId
            ? `/api/premium-videos/${encodeURIComponent(jobId)}/images/${encodeURIComponent(imageId)}`
            : '';
        editor.dataset.previewReady = '0';
        image.onload = () => paintCropPreview(editor);
        image.onerror = () => paintCropPreview(editor);
        thumbnail.hidden = !imageUrl;
        if (imageUrl) {
            image.src = imageUrl;
            thumbnail.src = imageUrl;
        } else {
            image.removeAttribute('src');
            thumbnail.removeAttribute('src');
        }
        const sourceUrl = option && option.dataset.sourceUrl || '';
        if (sourceUrl) link.href = sourceUrl;
        else link.removeAttribute('href');
        link.textContent = option && option.dataset.sourceTitle || '';
        link.hidden = !sourceUrl;
        label.hidden = Boolean(sourceUrl);
        label.textContent = imageId
            ? (option && option.dataset.sourceTitle || '来源信息缺失')
            : '';
        description.textContent = option && option.dataset.description || '';
        paintCropPreview(editor);
    }

    async function saveEvidence(button) {
        if (savingEvidence || !currentJob) return;
        const editor = button.closest('[data-evidence-line]');
        const plan = parsePlanJson(currentJob.plan_json);
        const lineId = editor && editor.dataset.evidenceLine;
        const line = plan && Array.isArray(plan.lines)
            ? plan.lines.find((row) => row && String(row.id || '') === lineId)
            : null;
        const imageId = editor && editor.querySelector('[data-evidence-image]')?.value;
        if (!line || !imageId) {
            setStatus('请选择可用的证据图片');
            return;
        }
        const crop = readEvidenceCrop(editor);
        if (!evidenceCropIsValid(crop)) {
            setStatus('裁切范围必须在素材边界内');
            return;
        }
        if (editor.dataset.previewReady !== '1') {
            setStatus('证据图片无法读取，请重新选择或重试');
            return;
        }
        line.evidence_asset_id = imageId;
        line.visual = {...(line.visual || {}), type: 'image', image_id: imageId, crop};
        savingEvidence = true;
        button.disabled = true;
        setStatus('正在保存证据素材和裁切');
        try {
            const response = await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}/plan`, {
                method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({
                    production_mode: currentJob.production_mode,
                    profile_id: plan.profile_id || currentJob.profile_id || '',
                    template_id: plan.template_id || null,
                    lines: plan.lines,
                }),
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                setStatus(payload.detail || '证据设置没有保存');
                return;
            }
            setStatus('证据素材和裁切已保存');
            await load();
        } finally {
            savingEvidence = false;
            button.disabled = false;
        }
    }

    let optimistic = '';

    function paint(payload) {
        const job = payload.job || {};
        currentJob = job;
        document.querySelectorAll('.pv-stage').forEach((node) => {
            node.classList.toggle('active', node.dataset.stage === job.stage);
        });
        const thread = document.getElementById('thread');
        const messages = payload.messages || [];
        let html = messages.map(renderMessage).join('');
        const echoed = messages.some((message) => message.role === 'user' && message.body === optimistic);
        const hasSkill = messages.some((message) => parseCard(message.card_json).skill);
        if (optimistic && !echoed) {
            html += renderMessage({role: 'user', body: optimistic, card_json: ''});
        }
        if (optimistic && !hasSkill) {
            html += renderMessage({
                role: 'agent',
                body: '正在根据你的话决定用哪些技能',
                card_json: JSON.stringify({skill: '导演', state: 'running'}),
            });
        }
        thread.innerHTML = html;
        const agree = document.getElementById('agree');
        agree.disabled = payload.agree_enabled === false;
        agree.dataset.stage = stageName(job.stage);
        paintProfiles(payload);
        const hasPlan = paintPlan(job);
        showCut(job, hasPlan);
        thread.scrollTop = thread.scrollHeight;
    }

    const cutCollapseKey = 'premium-video-cut-collapsed';

    function applyCutCollapsed(collapsed) {
        const panel = document.getElementById('pv-cut-panel');
        const toggle = document.getElementById('pv-cut-toggle');
        if (!panel || !toggle) return;
        panel.dataset.collapsed = collapsed ? '1' : '0';
        toggle.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        toggle.textContent = collapsed ? '‹' : '›';
        toggle.title = collapsed ? '展开预览' : '收起预览';
        try {
            localStorage.setItem(cutCollapseKey, collapsed ? '1' : '0');
        } catch (e) { /* ignore */ }
    }

    function initCutPanel() {
        const toggle = document.getElementById('pv-cut-toggle');
        if (!toggle || toggle.dataset.bound === '1') return;
        toggle.dataset.bound = '1';
        let collapsed = false;
        try {
            collapsed = localStorage.getItem(cutCollapseKey) === '1';
        } catch (e) { /* ignore */ }
        applyCutCollapsed(collapsed);
        toggle.addEventListener('click', () => {
            const panel = document.getElementById('pv-cut-panel');
            applyCutCollapsed(panel && panel.dataset.collapsed !== '1');
        });
    }

    function showCut(job, hasPlan) {
        const panel = document.getElementById('pv-cut-panel');
        const player = document.getElementById('pv-player');
        const open = document.getElementById('pv-open');
        const cut = document.getElementById('pv-cut');
        const divider = document.getElementById('pv-cut-divider');
        if (!panel || !player || !open || !cut) return;
        initCutPanel();
        const url = (job && job.video_url) || '';
        const showVideo = Boolean(url);
        if (!showVideo && !hasPlan) {
            panel.hidden = true;
            cut.hidden = true;
            if (divider) divider.hidden = true;
            return;
        }
        panel.hidden = false;
        cut.hidden = !showVideo;
        if (divider) divider.hidden = !(hasPlan && showVideo);
        if (showVideo) {
            if (player.dataset.src !== url) {
                player.dataset.src = url;
                player.src = url;
            }
            open.href = url;
        }
    }

    let paintingProfiles = false;

    function paintProfiles(payload) {
        const select = document.getElementById('pv-profile');
        if (!select) return;
        const profiles = payload.profiles || [];
        const current = (payload.job && payload.job.profile_id) || '';
        paintingProfiles = true;
        const options = profiles.length
            ? ['<option value="">未选方案</option>']
            : ['<option value="">先到数字人页面保存并试听</option>'];
        profiles.forEach((row) => {
            const id = escapeText(row.id).replace(/"/g, '');
            const suffix = row.voice_only ? ' · 只配音' : '';
            const name = escapeText((row.name || '未命名方案') + suffix).replace(/"/g, '&quot;');
            options.push(`<option value="${id}">${name}</option>`);
        });
        select.innerHTML = options.join('');
        select.value = current && profiles.some((row) => row.id === current) ? current : '';
        select.disabled = !profiles.length;
        paintingProfiles = false;
    }

    function setStatus(text) {
        const node = document.getElementById('pv-status');
        if (node) node.textContent = text || '';
    }

    function sleep(ms) {
        return new Promise((resolve) => setTimeout(resolve, ms));
    }

    async function load() {
        const response = await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}`);
        if (!response.ok) return null;
        const payload = await response.json();
        paint(payload);
        return payload;
    }

    async function postMessage(text) {
        return fetch(`/api/premium-videos/${encodeURIComponent(jobId)}/messages`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({text}),
        });
    }

    let sending = false;

    async function send(text) {
        if (sending) return;
        sending = true;
        optimistic = text;
        const draft = document.getElementById('draft');
        const submit = document.querySelector('#composer button[type="submit"]');
        if (submit) submit.disabled = true;
        setStatus('正在处理，请稍等');
        try {
            const before = await load();
            const beforeCount = before ? (before.messages || []).length : -1;
            const posted = postMessage(text);
            const timer = setInterval(() => { load().catch(() => {}); }, 2000);
            let response;
            try {
                response = await posted;
            } finally {
                clearInterval(timer);
            }
            if (response.status !== 409) {
                if (response.ok) {
                    draft.value = '';
                    optimistic = '';
                }
                setStatus(response.ok ? '' : '发送没有成功');
                await load();
                return;
            }
            setStatus('这一步还在进行');
            const started = Date.now();
            while (Date.now() - started < 180000) {
                await sleep(2000);
                const payload = await load();
                const count = payload ? (payload.messages || []).length : -1;
                if (beforeCount >= 0 && count > beforeCount) break;
            }
            const again = await postMessage(text);
            if (again.ok) {
                draft.value = '';
                optimistic = '';
                setStatus('');
            } else if (again.status === 409) {
                setStatus('这一步还在进行，输入已保留');
            } else {
                setStatus('发送没有成功');
            }
            await load();
        } catch (e) {
            setStatus('发送没有成功');
        } finally {
            sending = false;
            optimistic = '';
            if (submit) submit.disabled = false;
        }
    }

    document.getElementById('composer').addEventListener('submit', (event) => {
        event.preventDefault();
        const text = document.getElementById('draft').value;
        if (text.trim()) send(text);
    });

    document.getElementById('pv-profile').addEventListener('change', async () => {
        if (paintingProfiles) return;
        const select = document.getElementById('pv-profile');
        setStatus('正在选用出镜方案');
        try {
            const response = await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}/profile`, {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({profile_id: select.value}),
            });
            setStatus(response.ok ? '' : '出镜方案没有选上');
            await load();
        } catch (e) {
            setStatus('出镜方案没有选上');
        }
    });

    document.getElementById('agree').addEventListener('click', async () => {
        const button = document.getElementById('agree');
        if (button.disabled) return;
        button.disabled = true;
        setStatus(button.dataset.stage === '配音' ? '正在生成配音' : '正在处理这一步');
        try {
            const response = await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}/agree`, {method: 'POST'});
            const data = await response.json().catch(() => ({}));
            const payload = await load();
            if (!response.ok) {
                const detail = data && data.detail;
                setStatus(typeof detail === 'string' ? detail : '这一步没有完成');
                return;
            }
            if (data.error || data.notice) {
                setStatus(data.error || data.notice);
                return;
            }
            const timeline = payload && payload.job ? JSON.parse(payload.job.timeline_json || '{}') : {};
            const lines = Array.isArray(timeline.lines) ? timeline.lines : [];
            const hasAudio = lines.some((line) => line && line.audio_path);
            if (payload && payload.job && payload.job.stage === 'narration' && !hasAudio) {
                setStatus('配音还没有开始');
                return;
            }
            setStatus('');
        } catch (e) {
            setStatus('这一步没有完成');
        }
    });

    load();
})();
