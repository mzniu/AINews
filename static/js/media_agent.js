(function () {
    const packageHost = document.getElementById('package');
    const listHost = document.getElementById('work-list');
    const threadHost = document.getElementById('thread');
    const productionMode = document.getElementById('production-mode');
    const referenceTools = document.getElementById('reference-tools');
    let referenceRequest = 0;
    let opening = false;
    const WORK_KEY = 'ainews-media-agent-work';
    let current = null;
    let activityMonitor = null;
    let pendingDelete = '';
    let pendingHostDelete = '';
    let listToken = 0;
    let workToken = 0;
    const remake = window.createRemakeStudio({
        api, openWork, loadList,
        close() {
            const url = new URL(location.href);
            url.searchParams.delete('remake');
            history.replaceState(history.state, '', url);
            updateWorkUrl(current?.id);
            if (current) remember(current.id);
            else sessionStorage.removeItem(WORK_KEY);
        },
    });
    const recipes = window.createVideoRecipes({
        api, escapeAttr, active: () => current, materialPack, productionMode,
        changeReference, chooseArticle, openWork, stageRecipe,
        pickReference, showError,
    });

    function escapeText(value) {
        return String(value || '').replace(/[&<>]/g, (ch) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[ch]));
    }

    function escapeAttr(value) {
        return escapeText(value).replace(/"/g, '&quot;');
    }

    function listKind(line) {
        if (/^[-•]\s+/.test(line)) return 'ul';
        if (/^\d+[.、]\s+/.test(line)) return 'ol';
        if (/^[A-H][.、]\s+/.test(line)) return 'ol-a';
        return '';
    }

    function statusLineClass(line) {
        if (/^(技能没有完成|这一轮计划已丢弃|这一版没有采纳|导演这一轮没有完成|未检测到)/.test(line)) return 'is-alert';
        if (/^(计划已更新|这一轮没有改计划)/.test(line)) return 'is-quiet';
        return '';
    }

    function linkifyPaths(value) {
        const text = String(value || '');
        const pattern = /(?:^|[^A-Za-z0-9])([A-Za-z]:\\(?:[^\\/:*?"<>|\r\n\s']+\\)*[^\\/:*?"<>|\r\n\s']+|[A-Za-z]:\/(?!\/)(?:[^\\/:*?"<>|\r\n\s']+\/)*[^\\/:*?"<>|\r\n\s']+|data[\\/](?:[^\\/:*?"<>|\r\n\s']+[\\/])*[^\s\\/:*?"<>|\r\n']+)/g;
        let html = '';
        let last = 0;
        for (const match of text.matchAll(pattern)) {
            const start = match.index + match[0].length - match[1].length;
            let path = match[1].replace(/[.,;:，。、；：)）\]】"'`]+$/u, '');
            if (path.length < 4 || !/[\\/]/.test(path.slice(2))) continue;
            html += escapeText(text.slice(last, start));
            html += `<a class="ma-path" href="#" data-path="${escapeAttr(path)}" title="点击打开，右键打开所在文件夹">${escapeText(path)}</a>`;
            last = start + path.length;
        }
        html += escapeText(text.slice(last));
        return html;
    }

    function headingText(line) {
        const text = String(line || '').trim();
        const bold = text.match(/^\*\*([^*]+)\*\*$/) || text.match(/^__([^_]+)__$/);
        if (bold) return bold[1].trim();
        const hash = text.match(/^#{1,3}\s+(.+)$/);
        return hash ? hash[1].trim() : '';
    }

    function renderInline(raw) {
        const text = String(raw || '');
        const pattern = /`([^`\n]+)`|\*\*([^*\n]+)\*\*|__([^_\n]+)__/g;
        let html = '';
        let last = 0;
        for (const match of text.matchAll(pattern)) {
            html += linkifyPaths(text.slice(last, match.index));
            if (match[1] != null) {
                html += `<code>${linkifyPaths(match[1])}</code>`;
            } else {
                html += `<strong>${linkifyPaths(match[2] != null ? match[2] : match[3])}</strong>`;
            }
            last = match.index + match[0].length;
        }
        html += linkifyPaths(text.slice(last));
        return html;
    }

    function formatMessage(value) {
        const text = String(value || '').trim();
        if (!text) return '';
        const html = [];
        text.split(/\n{2,}/).forEach((block) => {
            const lines = block.split('\n').map((line) => line.trim()).filter(Boolean);
            let index = 0;
            while (index < lines.length) {
                const kind = listKind(lines[index]);
                if (kind) {
                    const items = [];
                    while (index < lines.length && listKind(lines[index]) === kind) {
                        items.push(lines[index].replace(/^([-*•]|\d+[.、]|[A-H][.、])\s+/, ''));
                        index += 1;
                    }
                    const tag = kind === 'ul' ? 'ul' : 'ol';
                    const type = kind === 'ol-a' ? ' type="A"' : '';
                    html.push(`<${tag}${type}>${items.map((item) => `<li>${renderInline(item)}</li>`).join('')}</${tag}>`);
                    continue;
                }
                const title = headingText(lines[index]);
                if (title) {
                    html.push(`<h3 class="ma-md-title">${renderInline(title)}</h3>`);
                    index += 1;
                    continue;
                }
                const tone = statusLineClass(lines[index]);
                const line = renderInline(lines[index]);
                html.push(tone ? `<p class="ma-status-line ${tone}">${line}</p>` : `<p>${line}</p>`);
                index += 1;
            }
        });
        return html.join('');
    }

    async function api(url, options) {
        const response = await fetch(url, options);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = Array.isArray(data.detail)
                ? '请检查填写内容。' + data.detail.map(i => i.msg).join('，') : data.detail?.message || data.detail;
            const error = new Error(detail || '请求失败');
            error.code = data.detail?.code;
            error.detail = error.message;
            error.status = response.status;
            throw error;
        }
        return data;
    }

    function remember(id) {
        if (id) sessionStorage.setItem(WORK_KEY, id);
    }

    function bootWorkId() {
        return new URLSearchParams(location.search).get('work') || sessionStorage.getItem(WORK_KEY) || '';
    }

    function updateWorkUrl(id) {
        const url = new URL(location.href);
        url.searchParams.delete('remake');
        if (id) url.searchParams.set('work', id);
        else url.searchParams.delete('work');
        if (url.href !== location.href) history.replaceState(history.state, '', url);
    }

    function clearReference() {
        ++referenceRequest;
        referenceTools.replaceChildren();
        const url = new URL(location.href);
        if (url.searchParams.has('reference')) {
            url.searchParams.delete('reference');
            url.searchParams.delete('save_recipe');
            history.replaceState(history.state, '', url);
        }
    }

    function referenceOptions() {
        const form = document.getElementById('ref-options');
        if (!form) {
            if (referenceTools.firstChild) throw new Error('请先选择参考或关闭参考栏');
            return {};
        }
        if (form.dataset.recipe) {
            const duration = document.getElementById('ref-duration');
            if (!duration.reportValidity()) throw new Error('目标时长请填写 10 到 180 秒之间的整数');
            return {reference: {recipe_id: form.dataset.recipe, target_sec: Number(duration.value)}};
        }
        return {reference: {
            id: form.dataset.id, revision: Number(form.dataset.revision),
            target_sec: Number(document.getElementById('ref-duration').value),
            strategy: document.getElementById('ref-strategy').value,
            pacing: document.getElementById('ref-pacing').checked,
            visuals: document.getElementById('ref-visuals').checked,
        }};
    }

    function showError(error) {
        const host = referenceTools.firstChild ? referenceTools : starterHost();
        let note = host.querySelector('[role=alert]');
        if (!note) {
            note = document.createElement('p');
            note.className = 'ma-error';
            note.setAttribute('role', 'alert');
            host.prepend(note);
        }
        note.textContent = error.message || '操作失败，请重试';
        host.scrollTop = 0;
    }

    function stageRecipe(item, duration) {
        clearReference();
        referenceTools.innerHTML = `<div class="ma-ref-row" id="ref-options" data-recipe="${escapeAttr(item.id)}">
            <strong>待使用 · ${escapeText(item.name)} · 第 ${Number(item.revision)} 版</strong>
            <label>目标秒数 <input type="number" id="ref-duration" required min="10" max="180" value="${Number(duration)}"></label>
            <span>请从资讯库、热榜或链接选择新选题</span>
            <button type="button" class="ma-btn" id="ref-close">取消</button></div>`;
        document.getElementById('ref-close').onclick = clearReference;
        document.getElementById('start-library').focus();
        showArticles().catch(showError);
    }

    async function pickReference(id, saveRecipe = false) {
        const request = ++referenceRequest;
        referenceTools.innerHTML = '<div class="ma-ref-row"><strong>正在读取拆解…</strong><button type="button" class="ma-btn" id="ref-close">取消</button></div>';
        document.getElementById('ref-close').onclick = clearReference;
        const base = '/api/viral-ref/jobs';
        let data;
        try {
            data = await api(id ? base + '/' + encodeURIComponent(id) : base + '?limit=100');
        } catch (error) {
            if (request !== referenceRequest) return;
            referenceTools.querySelector('strong').textContent = '无法读取拆解，请从参考库重新选择';
            throw error;
        }
        if (request !== referenceRequest) return;
        const jobs = (id ? [data] : data.jobs || []).filter(j => j.status === 'analyzed' && j.blueprint_revision > 0);
        const options = jobs.map(j => `<option value="${escapeAttr(j.id)}">${escapeText(j.title || '未命名')} · 第 ${Number(j.blueprint_revision)} 版</option>`).join('');
        referenceTools.innerHTML = `<div class="ma-ref-row">
            <strong>${jobs.length ? '选择创作参考' : id ? '这条参考尚未完成拆解' : '最近 100 条中还没有已拆解的参考'}</strong>
            ${jobs.length ? '<select class="ma-btn" aria-label="选择参考" id="ref-select"><option value="">请选择已拆解的作品</option>' + options + '</select>' : ''}
            <a href="/viral-ref">打开参考库</a><button type="button" class="ma-btn" id="ref-close">关闭</button></div>`;
        document.getElementById('ref-close').onclick = clearReference;
        const select = document.getElementById('ref-select');
        if (!select) return;
        select.onchange = () => {
            const job = jobs.find(j => j.id === select.value);
            document.getElementById('ref-options')?.remove();
            if (!job) return;
            referenceTools.insertAdjacentHTML('beforeend', `<div id="ref-options" data-id="${escapeAttr(job.id)}" data-revision="${Number(job.blueprint_revision)}">
                <div class="ma-ref-row">
                    <label class="ma-lead-mode">创作方式<select id="ref-strategy"><option value="structure">借结构换选题</option><option value="commentary">同题独立解读</option></select></label>
                    <label class="ma-lead-mode">目标时长<select id="ref-duration">${[15,30,45,60,90,120,180].map(n => `<option value="${n}" ${n === 45 ? 'selected' : ''}>${n} 秒</option>`).join('')}</select></label>
                    <label><input id="ref-pacing" type="checkbox" checked> 参考节奏</label>
                    <label><input id="ref-visuals" type="checkbox" checked> 参考画面类型</label>
                    <a href="/viral-ref?job=${encodeURIComponent(job.id)}">查看拆解</a>
                    <button type="button" class="ma-btn" id="ref-save">存为视频打法</button>
                    ${job.source_kind === 'video' ? '<button type="button" class="ma-btn" id="ref-remake">复刻原片</button>' : ''}
                </div>
                <div class="ma-ref-row"><span>从资讯库、热榜或链接选择事实来源，另建参考稿。原片和逐字稿不会带入。</span>
                    ${current?.job.entry_article_id ? '<button type="button" class="ma-btn ma-btn-primary" id="ref-new">用当前资讯另建一版</button>' : ''}
                    ${current?.job.status === 'active' ? '<button type="button" class="ma-btn" id="ref-attach">绑定当前作品，保留原稿</button>' : ''}
                </div></div>`);
            document.getElementById('ref-attach')?.addEventListener('click', () => changeReference('PUT').catch(showError));
            document.getElementById('ref-new')?.addEventListener('click', () => chooseArticle(current.job.entry_article_id).catch(showError));
            document.getElementById('ref-save').onclick = () => recipes.fromReference(referenceOptions().reference, job);
            document.getElementById('ref-remake')?.addEventListener('click', () => remake.start(job.id));
        };
        if (id) {
            select.value = id;
            select.onchange();
            if (saveRecipe && select.value) {
                const reference = referenceOptions().reference;
                clearReference();
                await recipes.fromReference(reference, data);
            }
        }
    }

    async function changeReference(method, selection) {
        const id = current.id;
        const request = referenceRequest;
        const reference = method === 'PUT' ? selection || referenceOptions().reference : undefined;
        if (!await recipes.ready(id)) return false;
        await api('/api/premium-videos/' + encodeURIComponent(id) + '/reference', {
            method, headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(reference),
        });
        if (request === referenceRequest) clearReference();
        if (current?.id === id) await openWork(id);
        return true;
    }

    function materialPack(job) {
        try {
            return JSON.parse(job.materials_json || '{}') || {};
        } catch {
            return {};
        }
    }

    function referenceCard(job) {
        const ref = materialPack(job).reference;
        if (!Array.isArray(ref?.shots)) return '';
        const lines = planLines();
        const times = timelineLines().filter(line => line.duration > 0);
        const actual = times.length && times.length === lines.length && lines.every(line => times.some(t => t.id === line.id))
            ? times.reduce((sum, line) => sum + Number(line.duration), 0) : 0;
        const summary = lines.length ? `<p>当前 ${lines.length} 句 · ${actual ? '配音合计 ' + actual.toFixed(1) + ' 秒（不含间隔）' : '时长待配音确认'}。可在口播下为每句话安排多个镜头。</p>` : '';
        const shots = ref.shots.map(s => `<li>${Number(s.start).toFixed(1)}–${Number(s.end).toFixed(1)} 秒 · ${escapeText(s.role)}${s.method ? ' · ' + escapeText(s.method) : ''}</li>`).join('');
        const recipe = ref.source_kind === 'recipe';
        const origin = recipe ? recipes.summary(ref) : ref.id
            ? `<a href="/viral-ref?job=${encodeURIComponent(ref.id)}">查看最新拆解</a> · 本稿保留绑定时的结构` : '';
        return panel('reference', (recipe ? '视频打法' : '创作参考') + ' · 目标 ' + Number(ref.target_sec) + ' 秒', `
            <div class="ma-ref-card"><strong>${escapeText(ref.title || '未命名')}</strong> · 第 ${Number(ref.revision)} 版
                <p>${ref.strategy === 'structure' ? '借结构换选题' : '同题独立解读'} · ${ref.pacing ? '参考节奏' : '自由节奏'} · ${ref.visuals ? '参考画面类型' : '自选画面'}</p>
                <details><summary>${ref.shots.length} 段${ref.estimated ? '（估算）' : ''} · ${ref.pacing ? '建议时间轴' : '均分示意'}</summary><ol>${shots}</ol></details>
                ${summary}<p>${origin}</p>
                ${job.status === 'active' ? `<div class="ma-ref-row"><button type="button" id="ref-generate" class="ma-btn ma-btn-primary">生成原创分镜</button><button type="button" id="ref-remove" class="ma-btn">${recipe ? '解绑打法' : '解绑参考'}</button></div>` : ''}
            </div>`, true);
    }

    function stageLabel(stage) {
        return {plan: '计划', narration: '配音', avatar: '数字人', render: '成片'}[stage] || stage || '';
    }

    function productionModeLabel(mode) {
        if (mode === 'video_remake') return '原片复刻';
        return mode === 'digital_human_news' ? '数字人口播快讯' : '普通精品快讯';
    }

    function statusClass(status) {
        if (status === 'ready') return 'is-ready';
        if (status === 'qa_failed' || status === 'abandoned') return 'is-failed';
        if (status === 'active') return 'is-rendering';
        return '';
    }

    function jobTimeline() {
        try {
            return JSON.parse((current && current.job && current.job.timeline_json) || '{}') || {};
        } catch (error) {
            return {};
        }
    }

    function timelineLines() {
        const lines = jobTimeline().lines;
        return Array.isArray(lines) ? lines : [];
    }

    function artifactBlock() {
        const job = current.job;
        const textById = {};
        planLines().forEach((line) => {
            if (line && line.id) textById[line.id] = line.text || '';
        });
        const clips = timelineLines().filter((line) => line && (line.audio_path || line.avatar_path)).map((line, index) => {
            const seconds = Number(line.duration);
            const timing = seconds > 0 ? ` · ${Math.round(seconds * 10) / 10} 秒` : '';
            const base = '/api/premium-videos/' + encodeURIComponent(job.id) + '/lines/' + encodeURIComponent(line.id);
            const audio = line.audio_path ? `<audio controls preload="none" src="${base}/audio"></audio>` : '';
            const avatar = line.avatar_path ? `<video controls preload="none" src="${base}/avatar"></video>` : '';
            return `<li><strong>第 ${index + 1} 句${timing}</strong><p>${escapeText(textById[line.id] || '')}</p>${audio}${avatar}</li>`;
        }).join('');
        const track = jobTimeline().avatar;
        const preview = job.production_mode === 'digital_human_news' && track && track.path
            ? `<div class="ma-artifacts" data-avatar-preview><strong>全片数字人口型</strong><video controls preload="none" src="/api/premium-videos/${encodeURIComponent(job.id)}/avatar"></video></div>`
            : '';
        return preview + (clips ? `<ol class="ma-artifacts">${clips}</ol>` : '<p class="ma-note">还没有配音。</p>');
    }

    function materialImages() {
        const data = materialPack(current?.job || {});
        return Array.isArray(data.images) ? data.images : [];
    }

    function selectedShots() {
        const catalog = {};
        materialImages().forEach((row) => {
            if (row && row.id) catalog[String(row.id)] = row;
        });
        const shots = [];
        planLines().forEach((line, index) => {
            const visual = line && line.visual;
            const track = current.job.cutaway_editor?.[index]?.shots;
            const frames = track?.length ? track : [{kind: 'base'}];
            frames.forEach((shot, i) => {
                const id = shot.kind === 'base' && visual?.type === 'image' ? visual.image_id : shot.image_id;
                if (!id) return;
                const meta = catalog[String(id)] || {};
                shots.push({
                    key: [index, i, id].join(':'),
                    label: `第 ${index + 1} 句` + (track?.length ? ` · 镜头 ${i + 1}` : ''),
                    imageId: String(id),
                    text: line.text || '',
                    description: meta.description || (shot.kind === 'base' && visual?.reason) || '',
                    watermark: meta.watermark === true,
                });
            });
        });
        return shots;
    }

    function shotPreview(shot) {
        const jobId = current.job.id;
        const src = '/api/premium-videos/' + encodeURIComponent(jobId) + '/images/' + encodeURIComponent(shot.imageId);
        const mark = shot.watermark ? '<span class="ma-watermark">有水印</span>' : '';
        return `<figure class="ma-shot-preview">
            <img src="${src}" alt="${escapeAttr(shot.description || shot.label + '配图')}">
            <figcaption>${mark}<strong>${shot.label}</strong><p>${escapeText(shot.text || shot.description || '')}</p></figcaption>
        </figure>`;
    }

    function imageBoard() {
        const shots = selectedShots();
        if (!shots.length) return '<p class="ma-note">还没有选进镜头的配图。</p>';
        const selected = shots.some((shot) => shot.key === current.selectedShot) ? current.selectedShot : shots[0].key;
        current.selectedShot = selected;
        const cards = shots.map((shot) => {
            const src = '/api/premium-videos/' + encodeURIComponent(current.job.id) + '/images/' + encodeURIComponent(shot.imageId);
            const on = shot.key === selected;
            return `<button type="button" class="ma-shot${on ? ' is-selected' : ''}" data-key="${escapeAttr(shot.key)}" aria-pressed="${on ? 'true' : 'false'}">
                <img src="${src}" alt="">
                <small>${shot.label}${shot.watermark ? ' · 有水印' : ''}</small>
            </button>`;
        }).join('');
        const active = shots.find((shot) => shot.key === selected) || shots[0];
        return `<div class="ma-shots">${cards}</div>${shotPreview(active)}`;
    }

    function filmBlock() {
        const job = current.job;
        if (!job.video_url) return '<p class="ma-note">成片还没出来。</p>';
        return `<video controls preload="metadata" src="${escapeText(job.video_url)}"></video>`;
    }

    function publishCopyData() {
        const job = current && current.job;
        if (job && job.publish_copy && Array.isArray(job.publish_copy.platforms)) {
            return job.publish_copy;
        }
        const plan = currentPlan();
        if (plan.publish_copy && Array.isArray(plan.publish_copy.platforms)) {
            return plan.publish_copy;
        }
        return {platforms: []};
    }

    function publishCopyBlock() {
        const data = publishCopyData();
        const platforms = data.platforms || [];
        if (!current.job.video_url) {
            return '<p class="ma-note">出片后会按已配置平台生成发布文案。</p>';
        }
        if (!platforms.length) {
            return `<p class="ma-note">还没有发布文案。</p>
            <div class="ma-copy-toolbar">
                <button type="button" class="ma-btn" id="publish-copy-refresh">生成文案</button>
            </div>`;
        }
        const cards = platforms.map((row) => {
            const tags = (row.tags || []).map((tag) => `<code>#${escapeText(String(tag).replace(/^#/, ''))}</code>`).join('');
            const limits = row.limits || {};
            const meta = [
                row.hint || '',
                limits.max_title_length ? `标题 ≤ ${limits.max_title_length} 字` : '',
                limits.max_tags ? `标签 ≤ ${limits.max_tags} 个` : '',
            ].filter(Boolean).join(' · ');
            return `<article class="ma-copy-card" data-platform="${escapeAttr(row.platform_id || '')}">
                <h4>${escapeText(row.display_name || row.platform_id || '平台')}</h4>
                ${meta ? `<p class="ma-copy-meta">${escapeText(meta)}</p>` : ''}
                <div class="ma-copy-row"><strong>标题</strong><span>${escapeText(row.title || '—')}</span>
                <button type="button" class="ma-btn ma-copy-clip" data-field="title">复制</button></div>
                <div class="ma-copy-row"><strong>摘要</strong><span>${escapeText(row.summary || '—')}</span>
                <button type="button" class="ma-btn ma-copy-clip" data-field="summary">复制</button></div>
                <div class="ma-copy-row"><strong>标签</strong><div class="ma-copy-tags">${tags || '<span>—</span>'}</div>
                <button type="button" class="ma-btn ma-copy-clip" data-field="tags">复制</button></div>
            </article>`;
        }).join('');
        return `<div class="ma-copy-toolbar">
            <button type="button" class="ma-btn" id="publish-copy-refresh">刷新</button>
            <button type="button" class="ma-btn" id="publish-copy-llm">按平台润色</button>
        </div>${cards}`;
    }

    async function refreshPublishCopy(llm) {
        if (!current || !current.id) return;
        const url = '/api/premium-videos/' + encodeURIComponent(current.id) + '/publish-copy/generate';
        const data = await api(url, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({llm: Boolean(llm)}),
        });
        if (data.plan_json) current.job.plan_json = data.plan_json;
        if (data.publish_copy) current.job.publish_copy = data.publish_copy;
        paint();
    }

    function contentStudioData() {
        const job = current && current.job;
        if (job && job.content_studio) return job.content_studio;
        const plan = currentPlan();
        return plan.content_studio || {};
    }

    function contentStudioBlock() {
        const data = contentStudioData();
        const titles = data.title_suggestions || {};
        const brief = data.cover_brief || {};
        const candidates = (titles.candidates || []).slice(0, 8);
        const list = candidates.length
            ? `<ol class="ma-studio-titles">${candidates.map((row) => (
                `<li>${escapeText(row.text || '')}${row.strategy ? ' · ' + escapeText(row.strategy) : ''}</li>`
            )).join('')}</ol>`
            : '<p class="ma-note">写完多平台文案后会生成标题建议。</p>';
        const sizes = (brief.sizes || []).map((row) => escapeText((row.label || '') + ' ' + (row.ratio || ''))).join(' · ');
        const sug = data.suggestions || {};
        const nxt = sug.next || {};
        const suggestLine = nxt.tool
            ? `<p class="ma-note">导演建议 · ${escapeText(sug.phase || '')}：下一轮 <strong>${escapeText(nxt.tool)}</strong> — ${escapeText(nxt.reason || '')}</p>`
            : '';
        return `<div class="ma-copy-toolbar">
            <button type="button" class="ma-btn" id="content-studio-refresh">刷新</button>
        </div>
        ${suggestLine}
        <p class="ma-note">标题候选</p>${list}
        <p class="ma-note">封面 brief</p>
        <div class="ma-copy-card">
            <div class="ma-copy-row"><strong>主标</strong><span>${escapeText(brief.title_line || '—')}</span></div>
            <div class="ma-copy-row"><strong>Hook</strong><span>${escapeText(brief.hook || '—')}</span></div>
            ${sizes ? `<p class="ma-copy-meta">${sizes}</p>` : ''}
            <p class="ma-copy-meta">${escapeText(brief.notes || '按 guizang_cover 技能出图')}</p>
        </div>`;
    }

    async function refreshContentStudio() {
        if (!current || !current.id) return;
        const data = await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/content-studio');
        if (data.plan_json) current.job.plan_json = data.plan_json;
        if (data.content_studio) current.job.content_studio = data.content_studio;
        paint();
    }

    function bindContentStudioActions() {
        const btn = document.getElementById('content-studio-refresh');
        if (!btn) return;
        btn.addEventListener('click', () => {
            btn.disabled = true;
            refreshContentStudio().catch((error) => {
                btn.textContent = error.detail || error.message;
            }).finally(() => {
                if (btn.isConnected) btn.disabled = false;
            });
        });
    }

    function bindPublishCopyActions() {
        const refresh = document.getElementById('publish-copy-refresh');
        if (refresh) {
            refresh.addEventListener('click', () => {
                refresh.disabled = true;
                refreshPublishCopy(false).catch((error) => {
                    refresh.textContent = error.detail || error.message;
                }).finally(() => {
                    if (refresh.isConnected) refresh.disabled = false;
                });
            });
        }
        const llm = document.getElementById('publish-copy-llm');
        if (llm) {
            llm.addEventListener('click', () => {
                llm.disabled = true;
                refreshPublishCopy(true).catch((error) => {
                    llm.textContent = error.detail || error.message;
                }).finally(() => {
                    if (llm.isConnected) llm.disabled = false;
                });
            });
        }
        packageHost.querySelectorAll('.ma-copy-clip').forEach((button) => {
            button.addEventListener('click', () => {
                const card = button.closest('.ma-copy-card');
                if (!card) return;
                const field = button.dataset.field;
                let text = '';
                if (field === 'title' || field === 'summary') {
                    const row = button.closest('.ma-copy-row');
                    const span = row && row.querySelector('span');
                    text = span ? span.textContent.trim() : '';
                } else if (field === 'tags') {
                    const platformId = card.dataset.platform;
                    const row = publishCopyData().platforms.find((item) => item.platform_id === platformId);
                    text = (row && row.tags || []).map((tag) => '#' + String(tag).replace(/^#/, '')).join(' ');
                }
                if (!text || text === '—') return;
                navigator.clipboard.writeText(text).then(() => {
                    const label = button.textContent;
                    button.textContent = '已复制';
                    setTimeout(() => { button.textContent = label; }, 1200);
                });
            });
        });
    }

    function panel(id, title, body, openByDefault) {
        const existing = document.getElementById('panel-' + id);
        const open = existing ? existing.open : openByDefault;
        return `<details class="ma-panel" id="panel-${id}"${open ? ' open' : ''}>
            <summary>${escapeText(title)}</summary>
            <div class="ma-panel-body">${body}</div>
        </details>`;
    }

    function currentPlan() {
        try {
            return JSON.parse((current && current.job && current.job.plan_json) || '{}');
        } catch (error) {
            return {};
        }
    }

    function planLines() {
        const plan = currentPlan();
        return Array.isArray(plan.lines) ? plan.lines : [];
    }

    function scriptBody() {
        const lines = planLines();
        if (!lines.length) return '<p class="ma-note">还没有口播。</p>';
        const labels = {
            image_entrance: '配图入场',
            kinetic_title: '节拍大字',
            magazine_split: '杂志分栏',
            paper_compare: '纸面对照',
            blur_reveal: '模糊揭示',
            iris_open: '圆窗打开',
            light_leak: '漏光',
            flash_cut: '闪切',
            scanline: '扫描线',
            duotone: '双色',
            lower_third: '下三分',
            stagger_title: '逐字弹出',
            wipe_reveal: '横向擦开',
            clock_wipe: '时钟擦除',
            zoom_punch: '冲击推进',
            flip_in: '翻转入场',
            blinds: '百叶窗',
            film_burn: '胶片灼烧',
            halftone: '网点',
            quote_card: '引语卡',
        };
        const chapters = currentPlan().chapters;
        const byLine = {};
        if (Array.isArray(chapters)) {
            chapters.forEach((chapter) => {
                (chapter.line_ids || []).forEach((id) => { byLine[id] = chapter; });
            });
        }
        const rows = current.job.cutaway_editor || [];
        const editable = current.job.status === 'active';
        let html = planPlaybook();
        const gaps = rows.map((row, i) => row.issues.length
            ? `<button type="button" class="ma-btn" data-gap data-cutaway="${i}">第 ${i + 1} 句 · ${escapeText(row.issues[0])}</button>` : '').join('');
        if (gaps && editable) html += `<div class="ma-gaps"><strong>出片前待处理</strong>${gaps}</div>`;
        const pack = materialPack(current.job);
        const sources = new Map([...(pack.articles || []), ...(pack.related || [])].map(a => [a.id || a.story_id, a.title]));
        const locked = new Set(pack.locked_line_ids || []);
        const visuals = {card: '文字卡', image: '配图', avatar: '数字人出镜', motion: '动效'};
        let lastId = '';
        lines.forEach((line, index) => {
            const chapter = byLine[line.id];
            if (chapter && chapter.id !== lastId) {
                const name = labels[chapter.effect] || '配图入场';
                html += `<p class="ma-note">${escapeText(chapter.title || '本章')} · ${escapeText(name)}</p>`;
                if (chapter.copy) html += `<p class="ma-chapter-copy">${escapeText(chapter.copy)}</p>`;
                lastId = chapter.id;
            }
            const fixed = locked.has(String(line.id));
            const track = rows[index];
            let montage = '';
            if (track) {
                const count = track.shots.length;
                const label = count ? count + ' 个镜头' : '安排镜头';
                const tip = track.issues.length ? '待处理' : !count && track.suggestion.length ? '有分镜建议' : '';
                const action = editable && (!track.restricted || count)
                    ? `<button type="button" class="ma-btn" data-cutaway="${index}">${label}${tip ? ' · ' + tip : ''}</button>`
                    : escapeText(track.restricted || (count ? label : '主画面'));
                montage = `<div class="ma-track-link">${action}<span>${track.estimated ? '预计 ' : ''}${track.duration_sec.toFixed(1)} 秒</span></div>`;
            }
            const visual = line.visual || {};
            const lock = current.job.status === 'active' && line.id
                ? `<button type="button" class="ma-btn ma-lock" data-lock="${escapeAttr(line.id)}" aria-pressed="${fixed}" aria-label="${fixed ? '解锁' : '锁定'}第 ${index + 1} 句">${fixed ? '已锁定 · 解锁' : '锁定口播'}</button>` : '';
            html += `<div class="ma-field">
                <div class="ma-ref-row"><label for="line-${index}">第 ${index + 1} 句 · ${escapeText(visuals[visual.type] || '待配画面')}</label>${lock}</div>
                <textarea id="line-${index}" data-index="${index}" ${fixed ? 'readonly' : ''}>${escapeText(line.text || '')}</textarea>
                <small>来源 · ${escapeText(sources.get(line.source_article_id) || line.source_article_id || '待核对')}</small>
                ${montage}
                <span class="ma-error" id="line-error-${index}" role="alert"></span>
            </div>`;
        });
        return html;
    }

    function planPlaybook() {
        const playbook = currentPlan().playbook;
        if (!playbook || !playbook.name) return '';
        const reason = playbook.fallback ? '推荐不明显，用的是当前打法。' : (playbook.reason || '');
        return `<p class="ma-note">口播打法 · ${escapeText(playbook.name)}${reason ? '。' + escapeText(reason) : ''}</p>`;
    }

    async function loadList() {
        const token = ++listToken;
        const data = await api('/api/premium-videos/works');
        if (token !== listToken) return;
        const works = data.works || [];
        const activeId = current && current.id;
        listHost.innerHTML = (works.length ? '' : '<p class="ma-note">还没有作品。</p>')
            + works.map((work) => {
                const stage = work.status === 'active' ? ' · ' + (work.stage_label || '') : '';
                const mode = work.production_mode ? ' · ' + productionModeLabel(work.production_mode) : '';
                const confirming = pendingDelete === work.id;
                return `<div class="work-row">
                    <button type="button" class="work-link${work.id === activeId ? ' is-active' : ''}" data-id="${escapeText(work.id)}" ${work.id === activeId ? 'aria-current="true"' : ''}>
                        <span>${escapeText(work.title)}</span>
                        ${work.reference_title ? '<small>' + (work.reference_kind === 'recipe' ? '打法' : '参考') + ' · ' + escapeText(work.reference_title) + '</small>' : ''}
                        <small class="ma-status ${statusClass(work.status)}">${escapeText(work.status_label || '')}${escapeText(stage)}${escapeText(mode)}</small>
                    </button>
                    <button type="button" class="work-delete${confirming ? ' is-confirm' : ''}" data-id="${escapeText(work.id)}" aria-label="${confirming ? '确认删除选题' : '删除选题'}">${confirming ? '确认删除' : '删除'}</button>
                </div>`;
            }).join('');
        listHost.querySelectorAll('.work-link').forEach((button) => {
            button.addEventListener('click', () => {
                pendingDelete = '';
                clearReference();
                openWork(button.dataset.id);
            });
        });
        listHost.querySelectorAll('.work-delete').forEach((button) => {
            button.addEventListener('click', (event) => {
                event.stopPropagation();
                deleteWork(button.dataset.id).catch((error) => {
                    button.textContent = error.detail || error.message;
                });
            });
        });
    }

    async function deleteWork(id) {
        if (pendingDelete !== id) {
            pendingDelete = id;
            await loadList();
            return;
        }
        pendingDelete = '';
        try {
            await api('/api/premium-videos/' + encodeURIComponent(id), {method: 'DELETE'});
        } catch (error) {
            if (!/不存在/.test(error.detail || '')) throw error;
        }
        if (current && current.id === id) {
            current = null;
            sessionStorage.removeItem(WORK_KEY);
            updateWorkUrl('');
            starters();
        }
        await loadList();
    }

    async function openWork(id, {watchActivity: shouldWatchActivity = true, canApply = () => true} = {}) {
        const token = ++workToken;
        remember(id);
        const data = await api('/api/premium-videos/' + encodeURIComponent(id));
        if (data.job.production_mode === 'video_remake') {
            if (token !== workToken || !canApply()) return false;
            if (activityMonitor) activityMonitor.done = true;
            clearReference();
            current = null;
            starters();
            updateWorkUrl(id);
            await remake.open(data.job);
            await loadList();
            return true;
        }
        const work = {
            id: data.job.id,
            job: data.job,
            agree_enabled: data.agree_enabled,
            profiles: data.profiles || [],
            messages: data.messages || [],
            templates: [],
            templateId: '',
        };
        if (data.job.video_url && !(data.job.publish_copy && (data.job.publish_copy.platforms || []).length)) {
            try {
                const copied = await api('/api/premium-videos/' + encodeURIComponent(id) + '/publish-copy/generate', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({llm: false}),
                });
                if (copied.plan_json) work.job.plan_json = copied.plan_json;
                if (copied.publish_copy) work.job.publish_copy = copied.publish_copy;
            } catch (error) {
                /* keep client-side build from plan */
            }
        }
        try {
            const plan = JSON.parse(data.job.plan_json || '{}');
            work.templateId = plan.template_id || 'flash_news_portrait';
            const listed = await api('/api/ingestion/render-templates');
            work.templates = listed.templates || [];
        } catch (error) {
            work.templateId = 'flash_news_portrait';
        }
        try {
            const hosts = await api('/api/digital-human/profiles');
            work.hosts = hosts.profiles || [];
        } catch (error) {
            work.hosts = work.profiles || [];
        }
        if (token !== workToken || !canApply()) return false;
        current = work;
        updateWorkUrl(work.id);
        paint();
        loadList();
        if (shouldWatchActivity) startActivityWatch(id);
        return true;
    }

    function starterHost() {
        const host = document.getElementById('starter-results');
        host.hidden = false;
        return host;
    }

    function starters() {
        packageHost.innerHTML = '<p class="ma-note">选定资讯后，成片内容会显示在这里。</p>';
        threadHost.innerHTML = '<div class="ma-empty"><strong>对话会写在这里</strong><p>先在页头选定一篇资讯。说一句就能改脚本、配音或出片。</p></div>';
    }

    async function showArticles(query = '') {
        const data = await api('/api/media-agent/articles?q=' + encodeURIComponent(query));
        const host = starterHost();
        const choices = (data.articles || []).map((article) => (
            `<button type="button" class="pick" data-id="${escapeText(article.id)}">${escapeText(article.title)}</button>`
        )).join('');
        host.innerHTML = `<form id="ma-search" class="ma-ref-row">
            <input type="search" aria-label="按标题搜索资讯" placeholder="输入选题关键词，查找可核实的资讯" value="${escapeAttr(query)}">
            <button class="ma-btn" type="submit">搜索资讯</button>
            <button class="ma-btn" type="button">收起</button></form>` +
            (choices || '<p class="ma-note">没有匹配的资讯，试试更短的关键词，或粘贴来源链接。</p>');
        const form = document.getElementById('ma-search');
        form.onsubmit = (event) => {
            event.preventDefault();
            showArticles(form.querySelector('input').value.trim()).catch(showError);
        };
        form.querySelector('button[type=button]').onclick = () => host.replaceChildren();
        host.querySelectorAll('.pick').forEach((button) => {
            button.addEventListener('click', () => chooseArticle(button.dataset.id).catch(showError));
        });
    }

    async function showHot() {
        const data = await api('/api/media-agent/hot');
        const host = starterHost();
        host.innerHTML = (data.items || []).map((item) => (
            `<button type="button" class="pick" data-article-id="${escapeAttr(item.article_id || '')}" data-url="${escapeAttr(item.url || '')}">${escapeText(item.title)}</button>`
        )).join('') || '<p class="ma-note">热榜是空的。</p>';
        host.querySelectorAll('.pick').forEach((button) => {
            button.addEventListener('click', () => openHot(button));
        });
    }

    async function openHot(button) {
        const host = starterHost();
        const articleId = button.dataset.articleId || '';
        const url = button.dataset.url || '';
        host.innerHTML = '<p class="ma-note">正在打开这条热榜…</p>';
        try {
            if (articleId) {
                await chooseArticle(articleId);
                return;
            }
            if (!url) {
                host.innerHTML = '<p class="ma-note">这条热榜没有链接，没法开新对话。</p>';
                return;
            }
            const created = await pasteArticle(url);
            host.innerHTML = '';
            await openWork(created.job_id);
        } catch (error) {
            host.innerHTML = `<p class="ma-note">${escapeText(error.detail || error.message || '打开失败')}</p>`;
        }
    }

    async function chooseArticle(articleId, choice) {
        if (opening) return;
        opening = true;
        try {
            const created = await api('/api/premium-videos', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({article_id: articleId, production_mode: productionMode.value, ...(choice || referenceOptions())}),
            });
            clearReference();
            document.getElementById('starter-results').innerHTML = '';
            await openWork(created.job_id);
        } finally {
            opening = false;
        }
    }

    async function pasteArticle(url) {
        const created = await api('/api/media-agent/paste', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({url, production_mode: productionMode.value, ...referenceOptions()}),
        });
        clearReference();
        return created;
    }

    function hostStatus(profile) {
        return {untested: '未试听', testing: '正在试听', passed: '试听已通过', failed: '试听未通过'}[profile.test_status] || '未试听';
    }

    function hostKind(profile) {
        if (profile.avatar_kind === 'none' || profile.voice_only) return '只配音';
        if (profile.avatar_kind === 'image') return '出镜 · 图片';
        return '出镜 · 视频';
    }

    async function deleteHost(id) {
        if (pendingHostDelete !== id) {
            pendingHostDelete = id;
            paint();
            return;
        }
        pendingHostDelete = '';
        await api('/api/digital-human/profiles/' + encodeURIComponent(id), {method: 'DELETE'});
        await openWork(current.id);
    }

    function openHost(id) {
        const href = '/digital-human' + (id ? '?profile=' + encodeURIComponent(id) : '');
        if (window.parent && window.parent !== window) {
            window.parent.postMessage({type: 'ainews-open', href: href}, window.location.origin);
            return;
        }
        location.href = href;
    }

    function hostList(hosts) {
        if (!hosts.length) return '<p class="ma-note">还没有主播。点「配置主播」去添加。</p>';
        return hosts.map((profile) => {
            const confirming = pendingHostDelete === profile.id;
            return `<div class="host-row">
            <strong>${escapeText(profile.name || '未命名方案')}</strong>
            <div class="host-actions">
                <button type="button" class="ma-btn host-config" data-id="${escapeText(profile.id)}">修改</button>
                <button type="button" class="ma-btn host-delete${confirming ? ' is-confirm' : ''}" data-id="${escapeText(profile.id)}">${confirming ? '确认删除' : '删除'}</button>
            </div>
            <small>${escapeText(hostKind(profile))} · ${escapeText(hostStatus(profile))}</small>
        </div>`;
        }).join('');
    }

    function paint() {
        if (!current) {
            starters();
            return;
        }
        const job = current.job;
        renderThread();
        const lines = planLines();
        const profiles = (current.profiles || []).filter((profile) => profile.id);
        const hosts = current.hosts || profiles;
        const shots = selectedShots();
        const spoken = timelineLines().filter((line) => line && (line.audio_path || line.avatar_path));
        packageHost.innerHTML = `<div class="ma-package-head"><h2>${escapeText(job.entry_article_id ? '当前作品' : '未选素材')}</h2><span class="ma-status ${statusClass(job.status)}">${escapeText(productionModeLabel(job.production_mode))} · ${escapeText(stageLabel(job.stage))}</span></div>
            ${recipes.actions(job, lines.length)}
            ${referenceCard(job)}
            ${panel('images', '配图' + (shots.length ? ' · ' + shots.length : ''), imageBoard(), true)}
            ${panel('template', '模板', `<label class="ma-field">背景模板
                <select id="template">${(current.templates || []).map((item) => `<option value="${escapeText(item.id)}" ${item.id === current.templateId ? 'selected' : ''}>${escapeText(item.label || item.id)}</option>`).join('')}</select>
            </label>`, false)}
            ${panel('narration', '配音' + (spoken.length ? ' · ' + spoken.length : ''), `<label class="ma-field">这条作品使用
                <select id="profile">${profiles.map((profile) => `<option value="${escapeText(profile.id)}" ${profile.id === job.profile_id ? 'selected' : ''}>${escapeText(profile.name)}</option>`).join('')}<option value="">不选</option></select>
            </label>
            <div class="host-list">${hostList(hosts)}</div>
            <button type="button" class="ma-btn" id="host-new">配置主播</button>
            ${artifactBlock()}`, spoken.length > 0 || hosts.length > 0)}
            ${panel('script', '口播 · ' + lines.length, scriptBody(), true)}
            ${panel('film', '成片', filmBlock(), Boolean(job.video_url))}
            ${panel('content-studio', '内容工作室', contentStudioBlock(), true)}
            ${panel('publish-copy', '发布文案', publishCopyBlock(), Boolean(job.video_url))}
            <p class="ma-error" id="render-reason" role="alert">${escapeText(job.error || '')}</p>
            <div class="ma-actions">
                <button type="button" class="ma-btn ma-btn-primary" id="agree" ${current.agree_enabled ? '' : 'disabled'}>同意</button>
                <button type="button" class="ma-btn" id="abandon">放弃</button>
            </div>`;
        document.getElementById('ref-remove')?.addEventListener('click', () => changeReference('DELETE').catch(showError));
        document.getElementById('ref-generate')?.addEventListener('click', (event) => {
            const button = event.currentTarget;
            if (planLines().length && !button.dataset.confirm) {
                button.dataset.confirm = 'yes';
                button.textContent = '确认重写未锁定口播，配音可能需重做';
                setTimeout(() => {
                    delete button.dataset.confirm;
                    button.textContent = '生成原创分镜';
                }, 6000);
                return;
            }
            send('请用已装入的资讯，按绑定的参考结构生成原创口播和逐句画面计划，列出素材缺口。只更新计划，不配音、不出片、不发布。', true).catch(showError);
        });
        const newHost = document.getElementById('host-new');
        if (newHost) newHost.addEventListener('click', () => openHost(''));
        packageHost.querySelectorAll('.host-config').forEach((button) => {
            button.addEventListener('click', () => {
                pendingHostDelete = '';
                openHost(button.dataset.id);
            });
        });
        packageHost.querySelectorAll('.host-delete').forEach((button) => {
            button.addEventListener('click', () => {
                deleteHost(button.dataset.id).catch((error) => {
                    button.textContent = error.detail || error.message;
                });
            });
        });
        const profile = document.getElementById('profile');
        if (profile) {
            profile.addEventListener('change', async () => {
                await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/profile', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({profile_id: profile.value}),
                });
                await openWork(current.id);
            });
        }
        const template = document.getElementById('template');
        if (template) {
            template.addEventListener('change', () => saveTemplate(template.value));
        }
        // Blurring a script field starts a save before the shot button receives its click.
        let lineSave;
        current.waitForScript = async () => !lineSave || await lineSave;
        recipes.bind(job);
        packageHost.querySelectorAll('[data-cutaway]').forEach((button) => {
            button.onclick = async () => {
                const index = Number(button.dataset.cutaway);
                if (lineSave && !(await lineSave)) return;
                if (current?.id !== job.id || document.querySelector('dialog.ma-cut[open]')) return;
                const saved = current.job;
                const row = saved.cutaway_editor?.[index];
                if (!row || row.id !== job.cutaway_editor[index].id) return;
                window.openCutawayEditor({
                    job: saved, index, row, line: planLines()[index], pack: materialPack(saved), api, escapeAttr,
                    hasAudio: timelineLines().some(t => t.id === row.id && t.audio_path),
                    refreshed: async () => {
                        if (current?.id !== job.id) return;
                        await openWork(job.id);
                        packageHost.querySelector(`.ma-field [data-cutaway="${index}"]`)?.focus({preventScroll: true});
                    },
                });
            };
        });
        packageHost.querySelectorAll('[data-lock]').forEach((button) => {
            button.onclick = async () => {
                const id = current.id;
                button.disabled = true;
                try {
                    await api('/api/premium-videos/' + encodeURIComponent(id) + '/line-lock', {
                        method: 'PUT', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({line_id: button.dataset.lock, locked: button.getAttribute('aria-pressed') !== 'true'}),
                    });
                    if (current?.id === id) await openWork(id);
                } catch (error) {
                    button.disabled = false;
                    showError(error);
                }
            };
        });
        // Each request saves the whole script. Skip superseded snapshots and never
        // repaint over a sentence the user has started editing during a request.
        let scriptRevision = 0;
        packageHost.querySelectorAll('textarea[data-index]').forEach((field) => {
            let dirty = false;
            field.addEventListener('input', () => {
                dirty = true;
                scriptRevision++;
            });
            field.addEventListener('blur', () => {
                if (!dirty) return;
                dirty = false;
                const revision = scriptRevision;
                const canApply = () => current?.job === job && revision === scriptRevision && field.isConnected;
                lineSave = Promise.resolve(lineSave).then(() => canApply() && saveLines(field, canApply));
            });
        });
        bindPublishCopyActions();
        bindContentStudioActions();
        document.getElementById('agree').addEventListener('click', agree);
        document.getElementById('abandon').addEventListener('click', abandon);
        packageHost.querySelectorAll('.ma-shot').forEach((button) => {
            button.addEventListener('click', () => selectShot(button.dataset.key));
        });
    }

    function selectShot(key) {
        const shots = selectedShots();
        const shot = shots.find((item) => item.key === key);
        if (!shot) return;
        current.selectedShot = key;
        packageHost.querySelectorAll('.ma-shot').forEach((button) => {
            const on = button.dataset.key === key;
            button.classList.toggle('is-selected', on);
            button.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
        const preview = packageHost.querySelector('.ma-shot-preview');
        if (preview) preview.outerHTML = shotPreview(shot);
    }

    function templateValue() {
        const chosen = document.getElementById('template');
        return chosen ? chosen.value : (current.templateId || '');
    }

    async function saveTemplate(templateId) {
        const lines = planLines().map((line, index) => {
            const editor = document.getElementById('line-' + index);
            return Object.assign({}, line, {text: editor ? editor.value : line.text});
        });
        const profile = document.getElementById('profile');
        current.templateId = templateId;
        await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/plan', {
            method: 'PUT',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({profile_id: profile ? profile.value : '', lines: lines, template_id: templateId}),
        });
        await openWork(current.id);
    }

    async function saveLines(field, canApply) {
        const work = current;
        const lines = planLines().map((line, index) => {
            const editor = document.getElementById('line-' + index);
            return Object.assign({}, line, {text: editor ? editor.value : line.text});
        });
        const profile = document.getElementById('profile');
        try {
            await api('/api/premium-videos/' + encodeURIComponent(work.id) + '/plan', {
                method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({profile_id: profile ? profile.value : '', lines: lines, template_id: templateValue()}),
            });
            if (!canApply() || sessionStorage.getItem(WORK_KEY) !== work.id) return false;
            return await openWork(work.id, {canApply});
        } catch (error) {
            if (!canApply()) return false;
            const slot = document.getElementById('line-error-' + field.dataset.index);
            if (slot) slot.textContent = error.detail || error.message;
            return false;
        }
    }

    async function agree() {
        const button = document.getElementById('agree');
        button.setAttribute('aria-busy', 'true');
        button.textContent = '正在提交…';
        try {
            await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/agree', {method: 'POST'});
            await openWork(current.id);
        } catch (error) {
            button.removeAttribute('aria-busy');
            button.textContent = '同意';
            const reason = document.getElementById('render-reason');
            if (reason) reason.textContent = error.detail || error.message;
        }
    }

    async function abandon() {
        await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/abandon', {method: 'POST'});
        await openWork(current.id);
    }

    function messageTools(message) {
        if (!message || !message.card_json) return [];
        try {
            const card = JSON.parse(message.card_json);
            return Array.isArray(card.tools) ? card.tools : [];
        } catch (error) {
            return [];
        }
    }

    function renderTools(steps) {
        return (steps || []).map((step) => {
            const failed = step.state === 'error';
            const input = step.input ? `<pre class="ma-tool-io">${linkifyPaths(step.input)}</pre>` : '';
            const output = step.output
                ? `<p class="ma-tool-title">${failed ? '失败' : '输出'}</p><pre class="ma-tool-io">${linkifyPaths(step.output)}</pre>`
                : '';
            return `<div class="ma-tool${failed ? ' is-error' : ''}"><p class="ma-tool-title">${escapeText(step.title || step.name || '')}</p>${input}${output}</div>`;
        }).join('');
    }

    function renderThread() {
        const messages = (current && current.messages) || [];
        const liveSteps = (current && current.activity) || [];
        const running = liveSteps.some((step) => step.state === 'running');
        const pending = current && current.pending
            ? `<article class="ma-msg is-agent ma-pending" aria-live="polite"><strong>Agent</strong><div class="ma-body">${renderTools(liveSteps)}${running ? '' : formatMessage(current.pending)}</div></article>`
            : '';
        const body = messages.map((message) => {
            const role = message.role === 'user' ? 'user' : 'agent';
            const tools = role === 'agent' ? renderTools(messageTools(message)) : '';
            return `<article class="ma-msg is-${role}"><strong>${role === 'user' ? '你' : 'Agent'}</strong><div class="ma-body">${tools}${formatMessage(message.body)}</div></article>`;
        }).join('');
        threadHost.innerHTML = (body + pending) || '<div class="ma-empty"><p>说一句，导演会改计划。</p></div>';
        threadHost.scrollTop = threadHost.scrollHeight;
    }

    async function openConversationPath(path, reveal) {
        if (!current || !current.id || !path) return;
        try {
            await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/open-path', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({path: path, reveal: Boolean(reveal)}),
            });
            const note = threadHost.querySelector('.ma-path-note');
            if (note) note.remove();
        } catch (error) {
            const note = threadHost.querySelector('.ma-path-note');
            if (note) note.remove();
            threadHost.insertAdjacentHTML('beforeend', `<p class="ma-error ma-path-note" role="alert">${escapeText(error.detail || error.message || '打不开这个文件')}</p>`);
        }
    }

    threadHost.addEventListener('click', (event) => {
        const link = event.target.closest('.ma-path');
        if (!link) return;
        event.preventDefault();
        openConversationPath(link.dataset.path, false);
    });

    threadHost.addEventListener('contextmenu', (event) => {
        const link = event.target.closest('.ma-path');
        if (!link) return;
        event.preventDefault();
        openConversationPath(link.dataset.path, true);
    });

    function setSending(sending) {
        const button = document.querySelector('#composer button[type="submit"]');
        const input = document.getElementById('draft');
        if (button) button.disabled = sending;
        if (input) input.disabled = sending;
        for (const id of ['ref-generate', 'ref-remove', 'ref-attach', 'style-edit', 'recipe-save']) {
            const control = document.getElementById(id);
            if (control) control.disabled = sending;
        }
    }

    async function watchActivity(jobId, stop) {
        while (!stop.done && current && current.id === jobId) {
            try {
                const activity = await api('/api/premium-videos/' + encodeURIComponent(jobId) + '/activity');
                if (activity.busy) {
                    stop.observedBusy = true;
                    if (!stop.done && current && current.id === jobId) {
                        setSending(true);
                        current.pending = activity.label || current.pending;
                        current.activity = activity.steps || [];
                        renderThread();
                    }
                } else if (stop.observedBusy && current && current.id === jobId) {
                    setSending(false);
                    await openWork(jobId, {watchActivity: false});
                    stop.done = true;
                    if (activityMonitor === stop) activityMonitor = null;
                    return;
                } else if (stop.observedBusy || !stop.waitForStart) {
                    setSending(false);
                    stop.done = true;
                    return;
                }
            } catch (error) {
                /* Retry transient activity endpoint failures while this work is open. */
            }
            if (!stop.done) await new Promise((resolve) => setTimeout(resolve, 700));
        }
        if (activityMonitor === stop) activityMonitor = null;
    }

    function startActivityWatch(jobId, waitForStart = false) {
        if (activityMonitor && !activityMonitor.done && activityMonitor.jobId === jobId) {
            activityMonitor.waitForStart = activityMonitor.waitForStart || waitForStart;
            return activityMonitor;
        }
        if (activityMonitor) activityMonitor.done = true;
        const stop = {jobId, done: false, observedBusy: false, waitForStart};
        activityMonitor = stop;
        stop.promise = watchActivity(jobId, stop);
        return stop;
    }

    async function send(text, planOnly = false) {
        const cleaned = String(text || '').trim();
        if (!cleaned || (current && current.pending)) return;
        if (/^https?:\/\//i.test(cleaned)) {
            const data = await pasteArticle(cleaned);
            await openWork(data.job_id);
            return;
        }
        if (!current) return;
        const jobId = current.id;
        current.messages = (current.messages || []).concat([{role: 'user', body: cleaned}]);
        current.pending = '正在思考';
        current.activity = [];
        renderThread();
        setSending(true);
        const stop = startActivityWatch(jobId, true);
        let recoveredBusyTurn = false;
        try {
            await api('/api/premium-videos/' + encodeURIComponent(jobId) + '/messages', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({text: cleaned, plan_only: planOnly}),
            });
            stop.done = true;
            if (current && current.id === jobId) {
                current.pending = '';
                current.activity = [];
            }
            await openWork(jobId);
        } catch (error) {
            stop.done = true;
            if (error.status === 409) {
                recoveredBusyTurn = true;
                await openWork(jobId);
                const input = document.getElementById('draft');
                if (input) input.value = cleaned;
                return;
            }
            if (current && current.id === jobId) {
                current.pending = '';
                current.activity = [];
            }
            renderThread();
            throw error;
        } finally {
            stop.done = true;
            if (!recoveredBusyTurn) setSending(false);
            await stop.promise;
        }
    }

    function recipeShortcut(input, submitted = false) {
        const match = input.value.trim().match(/^[@＠]打法(.*)$/);
        if (!match || (!submitted && match[1])) return false;
        input.value = '';
        recipes.library(match[1].trim());
        return true;
    }

    document.getElementById('draft').addEventListener('input', (event) => {
        if (!event.isComposing) recipeShortcut(event.target);
    });
    document.getElementById('draft').addEventListener('compositionend', e => recipeShortcut(e.target));
    document.getElementById('composer').addEventListener('submit', (event) => {
        event.preventDefault();
        const input = document.getElementById('draft');
        if (recipeShortcut(input, true)) return;
        const text = input.value;
        input.value = '';
        send(text).catch((error) => {
            threadHost.insertAdjacentHTML('beforeend', `<p class="ma-error" role="alert">${escapeText(error.detail || error.message)}</p>`);
        });
    });

    document.getElementById('start-remake').addEventListener('click', () => remake.start());
    document.getElementById('start-recipes').addEventListener('click', () => recipes.library());
    document.getElementById('start-reference').addEventListener('click', () => pickReference().catch(showError));
    document.getElementById('start-library').addEventListener('click', () => showArticles().catch(showError));
    document.getElementById('start-hot').addEventListener('click', showHot);
    document.getElementById('start-paste').addEventListener('click', () => {
        document.getElementById('starter-results').innerHTML = '';
        document.getElementById('draft').focus();
    });

    const incoming = new URLSearchParams(location.search).get('reference');
    const remakeId = new URLSearchParams(location.search).get('remake');
    const boot = incoming || remakeId ? '' : bootWorkId();
    if (boot) openWork(boot).catch(() => starters());
    else starters();
    if (remakeId) remake.start(remakeId);
    else if (incoming) pickReference(incoming, new URLSearchParams(location.search).get('save_recipe') === '1').catch(showError);
    loadList().catch(() => {});
})();
