/* Video-first drafts live outside the article composer. Input changes stay local until Save. */
window.createRemakeStudio = function ({api, openWork, loadList, close}) {
    const modal = document.createElement('dialog');
    modal.id = 'remake-studio';
    modal.setAttribute('aria-label', '复刻原片');
    document.body.append(modal);
    const $ = selector => modal.querySelector(selector);
    const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[c]);
    const enc = encodeURIComponent;
    const clone = value => JSON.parse(JSON.stringify(value));
    const refs = '/api/viral-ref/jobs';
    const works = '/api/premium-videos';
    const send = (path, body, method = 'POST') => api(path, {
        method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const upload = (path, key, file) => {
        const body = new FormData();
        body.set(key, file);
        if (key === 'video') body.set('reuse', 'true');
        return api(path, {method: 'POST', body});
    };
    const sec = value => Number(Number(value).toFixed(2));
    const options = (items, value) => Object.entries(items).map(([k, v]) =>
        `<option value="${esc(k)}" ${k === value ? 'selected' : ''}>${esc(v)}</option>`).join('');
    const btn = (action, label, attrs = '') =>
        `<button type="button" data-do="${action}" ${attrs}>${label}</button>`;
    const disabled = condition => condition ? 'disabled' : '';
    const checked = value => value ? 'checked' : '';
    const blank = () => ({kind: 'base', presenter: 'full', position: 'right', weight: 1, trim_sec: 0,
        asset_id: '', image_id: '', need: '', licensed: false});
    const locks = {text: '锁定文案', picture: '锁定画面', order: '保留顺序'};
    const modes = {structure: '只参考结构', owned: '我的原片', licensed: '已获授权'};
    const hostKey = 'ainews-remake-presenter';
    let hosts = [], job, pack, snap, state, edit, source, endpoint, personal;
    let clock = [], sourceShots = new Map(), recorded = new Map();
    let part = 0, shotIndex = 0, pendingOnly = false, busy = false, dirty = false, poll, session = 0;
    let readOnly = false, panel = '', hits = [], query = '', afterConfirm = null;
    const active = () => edit.lines[part];
    const shot = () => active().shots[shotIndex];
    const selectedHost = () => hosts.find(p => p.id === $('#rm-host')?.value);
    const fragments = line => line.shot_ids.map(id => sourceShots.get(id)).filter(Boolean).sort((a,b) => a.start_sec - b.start_sec);
    const assetOf = row => pack.cutaway_assets?.find(a => a.id === row.asset_id);
    const issues = line => state.issues.filter(item => item.id === line.id);
    const locked = key => readOnly || active().locks.includes(key);
    const selected = yes => `aria-pressed="${!!yes}"`;
    const page = () => $('#rm-body');
    const localUrl = path => /^\/?data\//.test(path || '') ? '/' + path.replace(/^\//, '') : '';

    function message(text = '', error = false) {
        const node = $('#rm-status');
        node.textContent = text;
        node.classList.toggle('rm-error', error);
    }

    function busyState(value) {
        busy = value;
        modal.setAttribute('aria-busy', String(busy));
        page().inert = busy;
        $('#rm-toolbar').inert = busy;
    }

    async function run(task, note) {
        if (busy) return;
        const token = session;
        busyState(true);
        message(note);
        try {
            await task();
            if (token === session && $('#rm-status').textContent === note) message();
        } catch (error) {
            if (token === session) message(error.message || '操作失败，请重试', true);
        } finally {
            if (token === session) busyState(false);
        }
    }

    function stopMedia(except) {
        modal.querySelectorAll('video, audio').forEach(el => {
            if (el !== except && !el.paused) el.pause();
        });
    }
    function thumbnail(row, src, preload = 'metadata') {
        const name = esc(row.name);
        const label = `data-enlarge="${name}" aria-label="放大预览 · ${name}" type="button"`;
        return row.kind === 'video'
            ? `<div class="rm-thumbnail"><video muted controls playsinline preload="${preload}" src="${src}"></video>
                <button ${label}>放大预览</button></div>`
            : `<button class="rm-thumbnail" ${label}><img loading="lazy" src="${src}" alt="${name}"><span>放大预览</span></button>`;
    }

    // The library and storyboard intercept clicks inside their own dialogs.
    // Keep them mounted so closing a preview preserves selection and scroll.
    modal.addEventListener('click', event => {
        const trigger = event.target.closest('[data-enlarge]');
        if (!trigger || busy) return;
        event.stopPropagation();
        stopMedia();
        const original = trigger.closest('.rm-thumbnail').querySelector('img,video');
        const movie = original.tagName === 'VIDEO';
        const dialog = document.createElement('dialog');
        dialog.id = 'rm-zoom';
        dialog.className = 'rm-dialog';
        dialog.setAttribute('aria-label', '放大预览');
        dialog.innerHTML = `<div class="rm-row"><h2>${esc(trigger.dataset.enlarge)}</h2>
            <button type="button" autofocus>关闭预览</button></div>`;
        const media = original.cloneNode(false);
        if (movie) {
            media.muted = true;
            media.preload = 'auto';
            media.currentTime = original.currentTime;
        } else {
            media.loading = 'eager';
        }
        dialog.append(media);
        dialog.querySelector('button').onclick = () => dialog.close();
        dialog.oncancel = event => event.stopPropagation();
        dialog.onclose = () => {
            if (movie) {
                media.pause();
                if (media.readyState && original.isConnected) original.currentTime = media.currentTime;
            }
            dialog.remove();
        };
        modal.append(dialog);
        dialog.showModal();
    }, true);
    modal.addEventListener('play', event => {
        stopMedia(event.target);
        if (!modal.contains(event.target)) event.target.pause();
    }, true);
    modal.addEventListener('error', event => {
        const el = event.target;
        if (!el.matches('video,audio,img') || !el.parentElement) return;
        if (el.id === 'rm-source') {
            $('#rm-lost').hidden = false;
        } else if (!el.parentElement.querySelector('.rm-media-error')) {
            el.insertAdjacentHTML('afterend', '<span class="rm-media-error">无法预览，请检查文件或格式</span>');
        }
    }, true);

    function mount() {
        clearTimeout(poll);
        session++;
        stopMedia();
        job = edit = source = null;
        part = shotIndex = 0;
        panel = query = '';
        hits = [];
        dirty = pendingOnly = busy = readOnly = false;
        afterConfirm = null;
        modal.innerHTML = `<header class="rm-head"><strong>复刻原片</strong>
            <span id="rm-status" role="status"></span><div id="rm-toolbar" class="rm-row"></div>
            ${btn('close', '返回作品')}</header><section id="rm-body"></section>
            <section id="rm-confirm" hidden></section>`;
        if (!modal.open) {
            document.querySelectorAll('audio,video').forEach(el => el.pause());
            modal.showModal();
        }
        modal.scrollTop = 0;
    }

    function dismiss() {
        if (busy) return;
        clearTimeout(poll);
        session++;
        stopMedia();
        dirty = false;
        job = edit = source = null;
        modal.close();
        modal.replaceChildren();
        close();
        loadList().catch(() => {});
    }

    function confirmAction(title, text, ok, action, parts = 0) {
        afterConfirm = action;
        const box = $('#rm-confirm');
        box.innerHTML = `<div role="alertdialog" aria-label="${esc(title)}"><h2>${esc(title)}</h2>
            <p>${esc(text)}</p>
            ${parts > 1 ? `<div class="rm-col"><label><input type="checkbox" id="rm-regional">
                分段生成口型（实验性）</label><small>仅在主播完全隐藏时切分为 ${parts} 段。首次可能更慢，另存改稿时可复用未变化的片段。请检查重新出镜时的口型。</small></div>` : ''}
            <div class="rm-row">${btn('cancel', '继续编辑')}
            ${btn('accept', ok, 'class="rm-primary"')}</div></div>`;
        box.hidden = false;
        page().inert = true;
        $('.rm-head').inert = true;
        box.querySelector('button').focus();
    }
    function cancelConfirm() {
        $('#rm-confirm').hidden = true;
        afterConfirm = null;
        page().inert = false;
        $('.rm-head').inert = false;
    }
    function requestClose() {
        if (busy) return;
        if (afterConfirm) return cancelConfirm();
        if (dirty) return confirmAction('还没有保存', '关闭后将丢失本次修改。', '放弃改动', dismiss);
        dismiss();
    }
    modal.oncancel = e => { e.preventDefault(); requestClose(); };
    window.addEventListener('beforeunload', event => {
        if (modal.open && (dirty || busy)) { event.preventDefault(); event.returnValue = ''; }
    });

    async function presenters() {
        const result = await api('/api/digital-human/profiles').catch(() => ({}));
        hosts = (result.profiles || []).filter(p => p.test_status === 'passed' && p.likeness_authorized
            && p.avatar_kind !== 'none' && p.engine !== 'voice');
    }

    function hostControls(value) {
        const missing = value && !hosts.some(p => p.id === value);
        return `<div class="rm-row"><label>数字人<select id="rm-host" ${disabled(readOnly)}>
            <option value="">稍后选择</option>${missing ? `<option selected value="${esc(value)}">原主播不可用</option>` : ''}
            ${options(Object.fromEntries(hosts.map(h => [h.id, h.name])), value)}</select></label>
            <div class="rm-row" id="rm-person"></div><a href="/digital-human" target="_blank" rel="noopener">管理数字人</a>
            ${readOnly ? '' : btn('hosts', '刷新主播')}</div>`;
    }

    function showPerson() {
        const p = selectedHost();
        const path = localUrl(p?.avatar_path);
        const audio = localUrl(p?.sample_audio_path);
        const sample = localUrl(p?.sample_video_path);
        const visual = path && p.avatar_kind === 'image'
            ? `<img alt="形象" src="${esc(path)}">` : (sample || path)
                ? `<video controls playsinline preload="metadata" src="${esc(sample || path)}"></video>` : '';
        $('#rm-person').innerHTML = p ? `${visual}<span>${esc(p.voice_kind === 'clone' ? '我的音色' : p.preset_voice_id || '预设音色')}</span>
            ${audio ? `<audio controls preload="none" src="${esc(audio)}"></audio>` : ''}`
            : '<small>只显示已授权、试播通过的形象</small>';
    }

    function scopeControls(duration, rights = {}) {
        return `<div class="rm-row"><label>使用范围<select id="rm-basis">${options(modes, rights.basis)}</select></label>
            <div id="rm-rights" class="rm-row" ${!rights.basis || rights.basis === 'structure' ? 'hidden' : ''}>
            <label><input type="checkbox" id="rm-picture" ${checked(rights.picture)}>画面</label>
            <label><input type="checkbox" id="rm-script" ${checked(rights.script)}>口播文案</label>
            <label>从<input id="rm-start" type="number" min="0" max="${duration}" step="any" value="${rights.start_sec ?? 0}"></label>
            <label>到<input id="rm-end" type="number" min="0" max="${duration}" step="any" value="${rights.end_sec ?? duration}">秒</label>
            </div></div><small>只参考结构时不会带入原片文案和画面。原声、配乐始终不进入成片。</small>`;
    }

    function rights() {
        const basis = $('#rm-basis').value;
        return basis === 'structure' ? {basis} : {basis, picture: $('#rm-picture').checked, script: $('#rm-script').checked,
            start_sec: $('#rm-start').valueAsNumber, end_sec: $('#rm-end').valueAsNumber};
    }

    async function library() {
        clearTimeout(poll);
        source = null;
        const data = await api(refs + '?limit=100');
        const items = (data.jobs || []).filter(row => row.source_kind === 'video');
        page().innerHTML = `<section class="rm-setup"><h2>选择一条原片</h2>
            <p>用自己的讲法和数字人重新制作。原片与复刻稿分别保存。</p>
            <label class="rm-file">导入本地视频<input id="rm-import" type="file" accept=".mp4,.mov,.mkv,.webm"></label>
            <small>视频保存在本地参考库。先在本机拆解，不发送关键帧。</small>
            <h3>最近的参考片</h3>
            ${items.map(row => btn('pick', `<b>${esc(row.title)}</b><small>${row.status === 'analyzed'
                ? '已拆解 · 第 ' + Number(row.blueprint_revision) + ' 版' : row.status === 'analyzing' ? '正在拆解' : '待拆解'}</small>`,
                `data-id="${esc(row.id)}" class="rm-pick"`)).join('') || '<small>还没有参考片，可以从本地导入。</small>'}
            <a href="/viral-ref">打开参考库</a></section>`;
    }

    async function selectSource(id) {
        clearTimeout(poll);
        const row = await api(refs + '/' + enc(id));
        if (row.source_kind !== 'video') throw new Error('请选择视频原片');
        source = row;
        const duration = Number(row.blueprint?.duration_sec || row.duration_sec);
        const analyzed = row.status === 'analyzed' && row.blueprint_revision > 0 && duration;
        const analyzing = row.status === 'analyzing';
        page().innerHTML = `<section class="rm-setup">
            <div class="rm-row"><h2>${esc(row.title)}</h2>${btn('library', '换一条')}</div>
            <div class="rm-pair"><div>${row.video_url ? `<video aria-label="原片预览" controls playsinline preload="metadata"
                src="${esc(row.video_url)}"></video>` : ''}</div>
            <div class="rm-stack">${analyzed ? `<b>拆解第 ${row.blueprint_revision} 版 · ${sec(duration)} 秒 · ${row.blueprint?.segments?.length || 0} 个镜头</b>
                ${hostControls(hosts.find(h => h.id === localStorage.getItem(hostKey))?.id || '')}
                <label>目标时长<input id="rm-target" type="number" min="1" max="1800" value="${Math.min(1800, Math.max(1, Math.round(duration)))}">秒</label>
                ${scopeControls(duration)}
                ${btn('create', '创建复刻稿', 'id="rm-create" class="rm-primary"')}`
                : `<p>${esc(row.error || row.progress || '请先在本机完成拆解。')}</p>
                ${analyzing ? '正在本机拆解，可以返回作品，稍后从参考库继续。' : btn('analyze', '本地拆解', 'class="rm-primary"')}
                <a href="/viral-ref?job=${enc(row.id)}">查看拆解进度</a>`}</div></div></section>`;
        if (analyzed) showPerson();
        if (analyzing) poll = setTimeout(() => run(() => selectSource(id), '刷新拆解进度…'), 1800);
    }

    async function start(id) {
        mount();
        page().innerHTML = btn('library', '选择其他视频');
        await run(async () => {
            await presenters();
            if (id && id !== 'local') await selectSource(id);
            else await library();
        }, '读取原片和主播…');
    }

    async function create() {
        const profile_id = $('#rm-host').value;
        const data = await send(works + '/remakes', {id: source.id, revision: source.blueprint_revision,
            target_sec: $('#rm-target').valueAsNumber, profile_id, rights: rights()});
        if (profile_id) localStorage.setItem(hostKey, profile_id);
        await openWork(data.job_id);
    }

    function setJob(value, preferId) {
        job = value;
        endpoint = works + '/' + enc(job.id);
        pack = JSON.parse(job.materials_json);
        snap = pack.remake;
        sourceShots = new Map(snap.shots.map(s => [s.id, s]));
        personal = JSON.parse(job.plan_json).personal_style;
        state = job.remake;
        const timeline = JSON.parse(job.timeline_json || '{}');
        recorded = new Map((timeline.lines || []).map(r => [r.id, r.duration]));
        const cut = JSON.parse(job.qa_json || '{}').remake;
        clock = job.status === 'ready' && cut ? cut.lines.map(l => l.shots) :
            (state.preview_id ? timeline.preview?.clock : null) || [];
        edit = clone(state.edit);
        dirty = false;
        readOnly = !['active', 'qa_failed'].includes(job.status);
        part = Math.max(0, edit.lines.findIndex(l => l.id === preferId));
        shotIndex = Math.min(shotIndex, active().shots.length - 1);
        if (!state.issues.length) pendingOnly = false;
        paint();
    }

    async function open(value) {
        mount();
        await run(async () => {
            await presenters();
            setJob(value);
        }, '读取复刻稿…');
    }

    async function refresh() {
        const id = active().id;
        setJob((await api(endpoint)).job, id);
        loadList().catch(() => {});
    }

    function times() {
        let at = 0;
        const measured = state.audio_ready && edit.profile_id === state.edit.profile_id;
        const old = new Map(state.edit.lines.map(l => [l.id, l.text]));
        return edit.lines.map(line => {
            const from = at;
            const actual = measured && old.get(line.id) === line.text && recorded.get(line.id);
            const duration = actual || (line.text.trim() ? Math.max(1, line.text.trim().length / 4.5)
                : fragments(line).reduce((sum, f) => sum + f.end_sec - f.start_sec, 0) || 1);
            at += duration + .2;
            return {from, duration, end: from + duration, actual};
        });
    }

    function updateStatus() {
        const timings = times();
        const end = timings.at(-1).end;
        const total = timings.every(t => t.actual) ? '实配' : '预计';
        const diff = sec(end - edit.target_sec);
        $('#rm-timing').textContent = `${total} ${sec(end)} 秒 · 目标 ${edit.target_sec || '—'} 秒` +
            (diff ? `（${diff > 0 ? '多' : '少'} ${Math.abs(diff)} 秒）` : '');
        $('#rm-timing').classList.toggle('rm-warning', edit.strict_duration && Math.abs(diff) > 1 / 24);
        if (readOnly) return;
        $('#rm-save').disabled = !dirty;
        $('#rm-undo').disabled = dirty || !state.can_undo;
        $('#rm-export').disabled = dirty || !state.preview_id || !!state.issues.length;
        message(dirty ? '有未保存的修改' : `已保存 · 第 ${state.version} 版`);
    }

    function changed() {
        if (!dirty) {
            dirty = true;
            $('#rm-listen')?.remove();
            $('#rm-scope')?.removeAttribute('open');
            if ($('#rm-scope')) $('#rm-scope').hidden = true;
            if ($('#rm-result')) showDraft();
        }
        updateStatus();
    }

    function paint() {
        stopMedia();
        const style = edit.video_style;
        $('#rm-toolbar').innerHTML = readOnly ? btn('compare', '版本对比') + btn('duplicate', '另存一版') :
            btn('styles', personal ? esc(personal.name.slice(0, 12)) + ' · 第 ' + personal.revision + ' 版' : '个人风格',
                'aria-label="个人风格"') +
            btn('write', '按我的风格改稿') +
            btn('undo', '撤销保存', 'id="rm-undo"') + btn('save', '保存草稿', 'id="rm-save"') +
            btn('narrate', '配音试听') + btn('preview', '生成样片', 'class="rm-primary"') +
            btn('export', '正式导出', 'id="rm-export"');
        const scope = snap.rights;
        const used = [scope.picture && '画面', scope.script && '文案'].filter(Boolean).join('、');
        const result = job.status === 'ready' ? '成片已通过质检' : job.status === 'qa_failed' ? '质检未通过' : '';
        const qa = JSON.parse(job.qa_json || '{}');
        const manifest = qa.remake;
        page().innerHTML = `<div class="rm-summary">
            <input id="rm-title" aria-label="作品标题" value="${esc(edit.title)}" maxlength="160" ${disabled(readOnly)}>
            <b id="rm-timing"></b>
            <span>${esc(modes[scope.basis])}${used ? ` · ${used} ${sec(scope.start_sec)}–${sec(scope.end_sec)} 秒` : ''}</span>
            <a href="/viral-ref?job=${enc(snap.id)}" target="_blank" rel="noopener">拆解第 ${snap.revision} 版</a>
            <details id="rm-settings" ${!edit.profile_id && !readOnly ? 'open' : ''}>
                <summary>主播与样式 · ${esc(hosts.find(h => h.id === edit.profile_id)?.name || '选择主播')}</summary>
                <div class="rm-stack">${hostControls(edit.profile_id)}
                ${readOnly ? '' : btn('duplicate', '另存一版')}
                <div class="rm-row"><label>目标<input id="rm-target" type="number" min="1" max="1800" value="${edit.target_sec}" ${disabled(readOnly)}>秒</label>
                <label><input type="checkbox" id="rm-strict" ${checked(edit.strict_duration)} ${disabled(readOnly)}>严格时长</label>
                <label>样式<select data-style="preset" ${disabled(readOnly)}>${options({classic:'经典',signal:'蓝调科技',paper:'浅色专栏',ember:'暖色聚焦'}, style.preset)}</select></label>
                <label>字幕<select data-style="caption" ${disabled(readOnly)}>${options({standard:'标准',large:'大字幕'},style.caption)}</select></label>
                <label>转场<select data-style="transition" ${disabled(readOnly)}>${options({cut:'直接切换',soft:'柔和入场'},style.transition)}</select></label></div></div>
            </details>
            ${readOnly ? '' : `<details id="rm-scope"><summary>调整使用范围</summary>
                <div class="rm-stack">${scopeControls(snap.duration_sec, scope)}
                ${btn('scope', '更新使用范围')}</div></details>`}
            </div>
            ${result ? `<div class="rm-row rm-result"><b>${result}</b>${job.video_url ? `<a href="${esc(job.video_url)}" download>保存成片</a>` : ''}
                ${manifest ? `<span>出镜 ${Math.round(manifest.on_camera_ratio * 100)}% · 取用原片 ${manifest.direct_use.video} 段视频 / ${manifest.direct_use.image} 张图 / ${manifest.direct_use.script} 句 · 原声 0</span>` : ''}
                ${manifest?.lip_sync?.mode === 'regional' ? `<span>分段口型 · 共 ${manifest.lip_sync.parts} 段，复用 ${manifest.lip_sync.reused} 段</span>` : ''}
                ${manifest && qa.releaseReady && job.video_url && job.status === 'ready' ? btn('publish', '准备发布', 'class="rm-primary"') : ''}
                ${[job.error, ...(qa.errors || []), ...(qa.warnings || [])].filter(Boolean).map(e => `<span class="rm-warning">${esc(e)}</span>`).join('')}</div>
                <section class="rm-card rm-stack" id="rm-release" hidden></section>` : ''}
            <div class="rm-layout">
                <aside class="rm-card rm-rail"><div class="rm-row"><h2>分段</h2>
                    ${btn('pending', '仅看待确认', selected(pendingOnly))}
                    ${readOnly ? '' : btn('storyboard', '整片画面建议')}</div>
                    <div id="rm-parts"></div>
                    ${readOnly ? '' : btn('add', '添加段落', 'class="rm-add"')}
                </aside>
                <section class="rm-card rm-stage">
                    <div class="rm-players">
                        <div><h3>原片 <small id="rm-time"></small></h3>
                            <video id="rm-source" aria-label="原片" controls playsinline preload="metadata" src="${esc(state.source_url)}"></video>
                            <div id="rm-lost" hidden><small>原片已移走或无法解码。已取用的副本仍可使用。</small>
                                <label class="rm-file">重新关联同一原片<input type="file" id="rm-relink" accept=".mp4,.mov,.webm,.mkv"></label></div>
                        </div>
                        <div><h3 id="rm-draft-label">新版</h3><div id="rm-draft"></div></div>
                    </div>
                    <div id="rm-marks"></div>
                    <div id="rm-current"></div>
                </section>
                <section class="rm-card" id="rm-editor" aria-label="镜头与画面"></section>
            </div>`;
        showPerson();
        updateStatus();
        selectPart(part, shotIndex);
        if (readOnly) message('已保存 · 第 ' + state.version + ' 版');
    }

    function showList() {
        const timing = times();
        const list = $('#rm-parts');
        const previous = list.scrollTop;
        const rows = edit.lines.map((line, i) => {
            const count = issues(line).length;
            if (pendingOnly && !count) return '';
            return `<button type="button" data-part="${i}" ${selected(i === part)}>
                <b>${String(i + 1).padStart(2, '0')}　${esc(line.role)}</b>
                <small>${timing[i].actual ? '' : '约 ' }${sec(timing[i].duration)} 秒</small>
                <span>${esc(line.text || '待补口播')}</span>
                ${count ? `<em>${count} 项待确认</em>` : ''}
                ${line.locks.length ? '<small>已锁定</small>' : ''}</button>`;
        }).join('');
        list.innerHTML = rows || '<p>没有待确认的段落</p>';
        list.scrollTop = previous;
        const missing = state.issues.filter(i => !i.id);
        $('#rm-marks').innerHTML = `<div class="rm-row"><strong>新版时间轴</strong><small>${dirty ? '保存后重新核对待确认项' :
            state.issues.length ? `${state.issues.length} 项待确认` : '检查通过'}</small>
            ${missing.map(i => `<span class="rm-warning">${esc(i.message)}</span>`).join('')}</div>
            <div class="rm-track">${edit.lines.map((line, i) =>
                `<button type="button" data-segment="${i}" aria-label="第 ${i+1} 段 ${esc(line.role)}"
                    style="flex-grow:${timing[i].duration}" ${selected(i === part)}>${i + 1}</button>`).join('')}</div>`;
    }

    function selectPart(index, sub = 0, seek = true) {
        if (seek) stopMedia();
        part = index;
        shotIndex = sub;
        panel = '';
        const line = active();
        const frags = fragments(line);
        showList();
        const range = frags.map(s => `${sec(s.start_sec)}–${sec(s.end_sec)}`).join('、');
        $('#rm-time').textContent = range ? range + ' 秒' : '独立扩充';
        const seekTo = frags[0]?.start_sec;
        if (seek && seekTo !== undefined) $('#rm-source').currentTime = seekTo;
        const time = times()[part];
        const words = snap.utterances.filter(u => u.shot_ids.some(id => line.shot_ids.includes(id)));
        $('#rm-current').innerHTML = `<div class="rm-row"><h2>第 ${part + 1} 段</h2>
            <input id="rm-role" aria-label="段落作用" maxlength="20" value="${esc(line.role)}" ${disabled(readOnly)}>
            ${frags.map(f => btn('seek', `原片 ${sec(f.start_sec)} 秒`, `data-time="${f.start_sec}"`)).join('')}
            <small>新版 ${sec(time.from)}–${sec(time.end)} 秒${time.actual ? '' : '（估算）'}</small></div>
            ${words.length ? `<details><summary>范围内的原片口播</summary><p>${esc(words.map(w => w.text).join(''))}</p>
                ${btn('copy', '填入完整句', disabled(locked('text')))}</details>` : ''}
            <label class="rm-col">新版口播<textarea id="rm-text" maxlength="2000" rows="3" placeholder="用自己的话讲这一段" ${locked('text') ? 'readonly' : ''}>${esc(line.text)}</textarea></label>
            <label class="rm-col">依据或补充资料<input id="rm-note" value="${esc(line.source_note)}" maxlength="3000" placeholder="例如原始报告中的数值和出处" ${disabled(locked('text'))}></label>
            ${state.audio_ready && !dirty ? `<audio id="rm-listen" controls preload="metadata" aria-label="本段配音" src="${endpoint}/lines/${enc(line.id)}/audio?v=${state.version}"></audio>` : ''}
            ${issues(line).map(item => `<div class="rm-warning">${esc(item.message)}</div>`).join('')}
            ${readOnly ? '' : `<div class="rm-row">${Object.entries(locks).map(([key, label]) =>
                btn('lock', label, `data-key="${key}" ${selected(locked(key))}`)).join('')}</div>
                <div class="rm-row">${btn('up', '上移', disabled(!part || locked('order') || edit.lines[part-1]?.locks.includes('order')))}
                ${btn('down', '下移', disabled(part === edit.lines.length-1 || locked('order') || edit.lines[part+1]?.locks.includes('order')))}
                ${btn('split', '从光标拆分', disabled(locked('text') || locked('picture')))}
                ${btn('merge', '并入上一段', disabled(!part || line.locks.length || edit.lines[part-1]?.locks.length))}
                ${btn('remove', '移除此段', disabled(edit.lines.length === 1 || line.locks.length))}</div>`}`;
        showEditor();
        showDraft(seek);
    }

    function spanAt(i, j) {
        if (!dirty && clock[i]?.[j]) return clock[i][j];
        const timing = times();
        const time = timing[i], shots = edit.lines[i].shots;
        const start = Math.round(time.from * 24), end = Math.round((timing[i+1]?.from ?? time.end) * 24);
        const total = shots.reduce((n, shot) => n + shot.weight, 0) || 1;
        const before = shots.slice(0, j).reduce((n, shot) => n + shot.weight, 0);
        const from = Math.round((end - start) * before / total);
        return {from_frame:start + from, frames:Math.round((end - start) * (before + shots[j].weight) / total) - from};
    }

    function showShortage() {
        const el = $('#rm-short');
        if (!el) return;
        const span = spanAt(part, shotIndex);
        const available = Math.max(1, Math.round(assetOf(shot()).duration_sec * 24) - Math.round(shot().trim_sec * 24));
        const gap = span.return_frames ?? Math.max(0, span.frames - available);
        el.hidden = !gap;
        el.textContent = gap ? `画面短${span.return_frames == null ? '约' : ''} ${sec(gap / 24)} 秒，播完会切回全屏主播。可补镜头或调整裁点。` : '';
    }

    // Playback follows the selection until editing starts. Even pausing can queue
    // one last timeupdate, which must not recreate an input during IME composition.
    const editingPart = () => modal.querySelector(':is(#rm-current, #rm-editor) :is(input,textarea,select):focus');
    modal.addEventListener('focusin', () => {
        if (editingPart()) $('#rm-result')?.pause();
    });

    function followResult(event) {
        if (dirty || busy || !edit || afterConfirm || !clock.length || event.target.id !== 'rm-result' || editingPart() ||
            !modal.contains(event.target) || panel || modal.querySelector('dialog[open]')) return;
        const frame = Math.floor(event.target.currentTime * 24 + .0001);
        const i = clock.findLastIndex(row => row[0].from_frame <= frame);
        if (i < 0) return;
        const j = clock[i].findLastIndex(s => s.from_frame <= frame);
        if (i === part && j === shotIndex) return;
        selectPart(i, j, false);
        const first = fragments(active())[0];
        if (first && $('#rm-source').paused) $('#rm-source').currentTime = first.start_sec;
    }
    modal.addEventListener('timeupdate', followResult, true);
    modal.addEventListener('seeked', followResult, true);

    function showDraft(seek = true) {
        const host = $('#rm-draft');
        const row = shot();
        const asset = assetOf(row);
        const final = job.status === 'ready' && job.video_url;
        const url = !dirty && (final || state.preview_url || job.video_url);
        const p = hosts.find(h => h.id === edit.profile_id);
        const visual = localUrl(p?.avatar_path);
        $('#rm-draft-label').textContent = url ? final ? '正式成片' : state.preview_url ? '样片 · 数字人为定帧' : '质检未通过的成片' : '新版 · 当前镜头';
        if (url) {
            if (!$('#rm-result')) host.innerHTML = `<video id="rm-result" aria-label="新版" controls playsinline preload="metadata" src="${esc(url)}"></video>`;
            if (seek) $('#rm-result').currentTime = spanAt(part, shotIndex).from_frame / 24;
            return;
        }
        const path = asset ? endpoint + '/cutaway-assets/' + enc(asset.id)
            : row.image_id ? endpoint + '/images/' + enc(row.image_id) : '';
        const person = visual ? p.avatar_kind === 'image' ? `<img src="${esc(visual)}" alt="数字人形象">`
            : `<video src="${esc(visual)}" muted playsinline preload="metadata"></video>` : '<span>数字人</span>';
        const content = path ? asset?.kind === 'video'
            ? `<video src="${esc(path)}" controls playsinline muted preload="metadata"></video>`
            : `<img src="${esc(path)}" alt="当前镜头素材">`
            : `<strong id="rm-card-text">${esc(row.need || active().text || '口播字卡')}</strong>`;
        host.innerHTML = `<div class="rm-frame">${row.presenter === 'full' ? person : content}
            ${row.presenter === 'pip' ? `<div class="rm-pip rm-${row.position}">${person}</div>` : ''}</div>`;
        if (asset?.kind === 'video' && row.trim_sec) host.querySelector('video').currentTime = row.trim_sec;
    }

    function mediaPanel() {
        if (panel === 'extract') {
            const s = snap.rights;
            const f = fragments(active())[0];
            const start = Math.max(s.start_sec, f?.start_sec || 0);
            const end = Math.min(s.end_sec, f?.end_sec || s.end_sec);
            return `<div class="rm-stack"><small>可用 ${sec(s.start_sec)}–${sec(s.end_sec)} 秒。请检查人物和旧字幕是否遮挡操作。</small>
                <div class="rm-row"><label>入点<input id="rm-in" type="number" step="any" min="${s.start_sec}" max="${s.end_sec}" value="${start < end ? start : s.start_sec}"></label>${btn('mark-in', '用当前帧开始')}</div>
                <div class="rm-row"><label>出点<input id="rm-out" type="number" step="any" min="${s.start_sec}" max="${s.end_sec}" value="${start < end ? end : s.end_sec}"></label>${btn('mark-out', '用当前帧结束')}</div>
                <div class="rm-row">${btn('inspect', '检查首中尾') + btn('video', '截取静音片段') + btn('image', '取入点静帧')}</div>
                <div id="rm-inspect" class="rm-col" aria-live="polite"></div></div>`;
        }
        if (panel === 'images') return `<div class="rm-stack"><div class="rm-row">
            <input type="search" id="rm-search" aria-label="查找图库" maxlength="100" value="${esc(query)}" placeholder="输入画面关键词">
            ${btn('search', '搜索')}</div><small>确认有使用权限后才可出片</small>
            ${hits.map((item, i) => btn('choose-image', `<img loading="lazy" src="${endpoint}/images/${enc(item.image_id)}"
                alt="">${esc(item.description || '图库配图')}`, `data-index="${i}" class="rm-pick"`)).join('')}</div>`;
        return '';
    }

    function showEditor() {
        const row = shot();
        const asset = assetOf(row);
        const list = pack.cutaway_assets || [];
        const frozen = locked('picture');
        const frags = fragments(active());
        const map = {talking_head: '主播讲解', screen: '操作录屏', broll: '补充画面', text_card: '文字卡'};
        const choices = {full:'全屏主播',left:'左小窗',right:'右小窗',hidden:'仅旁白'};
        const mode = row.presenter === 'pip' ? row.position : row.presenter;
        const labels = {asset: asset?.name || '缺少素材', base: mode === 'full' ? '数字人全屏' : '口播字卡', image:'图库配图',missing:'待补画面'};
        $('#rm-editor').innerHTML = `<div class="rm-row"><h2>镜头与画面</h2><small>${frozen ? '只读' : '本段 ' + active().shots.length + ' 镜'}</small></div>
            <div class="rm-row">${active().shots.map((s, i) => btn('shot', '镜头 ' + (i+1), `data-index="${i}" ${selected(shotIndex === i)}`)).join('')}
            ${frozen ? '' : btn('add-shot', '加镜头', disabled(active().shots.length >= 12))}</div>
            <div class="rm-hint">${frags.length ? frags.map(f =>
                `${f.reviewed ? '段落已标注' : '段落推测'} · ${map[f.visual] ? '推测为' + map[f.visual] : '画面待判断'}${f.caption !== 'none' && f.caption !== 'unknown' ? ' · 注意旧字幕' : ''}`).join(' / ') : '独立扩充 · 请使用有依据的资料'}</div>
            <h3>数字人出镜</h3><fieldset ${disabled(frozen)}>
            <div class="rm-row">${Object.entries(choices).map(([key, label]) => btn('mode', label,
                `data-mode="${key}" ${selected(mode === key)}`)).join('')}</div>
            <h3>画面来源</h3>
            <strong>${esc(labels[row.kind])}</strong>
            ${asset && !asset.origin && !asset.library && !readOnly ? btn('share-media', '加入我的素材') : ''}
            ${row.kind === 'missing' ? `<input id="rm-need" aria-label="待补画面" maxlength="100" value="${esc(row.need)}">` : ''}
            ${row.kind === 'image' ? `<label><input id="rm-licensed" type="checkbox" ${checked(row.licensed)}>我有权使用这张图片</label>` : ''}
            ${asset?.kind === 'video' ? `<label>从第<input type="number" id="rm-trim" min="0" step="0.01" max="${asset.duration_sec}" value="${row.trim_sec}"> 秒开始 · 共 ${sec(asset.duration_sec)} 秒</label>` : ''}
            ${asset?.kind === 'video' ? '<p class="rm-warning" id="rm-short" hidden></p>' : ''}
            ${active().shots.length > 1 ? `<div class="rm-row"><label>时长权重<input id="rm-weight" type="number" min=".01" step=".01" max="10000" value="${row.weight}"></label>
                ${btn('earlier', '前移', disabled(!shotIndex)) + btn('later', '后移', disabled(shotIndex === active().shots.length - 1))}
                ${btn('remove-shot', '删除镜头')}</div>` : ''}
            ${readOnly ? '' : `<label class="rm-file">上传图片或视频<input type="file" id="rm-upload" accept=".png,.jpg,.jpeg,.webp,.mp4,.mov,.webm"></label>
                <small>仅限本稿使用。请上传自有或获授权的素材，视频将静音。</small>
                <div class="rm-row">${btn('extract', '取用原片', disabled(!snap.rights.picture) + ' ' + selected(panel === 'extract'))}
                ${btn('find-media', '我的素材') + btn('images', '选图库', selected(panel === 'images')) + btn('base', '用字卡') + btn('missing', '标为待补')}</div>
                ${!snap.rights.picture ? '<small>如需裁取原片，请先在上方调整使用范围。</small>' : ''}
                ${mediaPanel()}`}
            </fieldset>
            ${list.length ? `<details><summary>本稿素材 · ${list.length} 份</summary><div class="rm-stack">
                ${list.map((a,i) => `<div class="rm-asset">${thumbnail(a, endpoint + '/cutaway-assets/' + enc(a.id), 'none')}
                    ${btn('asset', '使用 · ' + esc(a.name), `data-index="${i}" ${disabled(frozen)}`)}</div>`).join('')}
            </div></details>` : ''}
            <details><summary>对应原片镜头 · ${frags.length} 个</summary>
                <div class="rm-stack">${snap.shots.map(s => `<label><input type="checkbox" data-origin="${esc(s.id)}"
                    ${disabled(frozen)} ${checked(active().shot_ids.includes(s.id))}>${esc(s.role)} · ${sec(s.start_sec)}–${sec(s.end_sec)} 秒</label>`).join('')}
                </div></details>`;
        showShortage();
    }

    function replaceShot(data) {
        const old = shot();
        const presenter = old.presenter === 'full' ? 'pip' : old.presenter;
        active().shots[shotIndex] = {...blank(), presenter, position: old.position, weight: old.weight, ...data};
        changed();
        panel = '';
        showDraft();
        showEditor();
    }

    function useAsset(asset) {
        if (!pack.cutaway_assets) pack.cutaway_assets = [];
        if (!pack.cutaway_assets.some(a => a.id === asset.id)) pack.cutaway_assets.push(asset);
        replaceShot({kind:'asset', asset_id:asset.id});
    }

    async function save() {
        if (!dirty) return;
        const saved = await send(endpoint + '/remake', edit, 'PUT');
        if (edit.profile_id) localStorage.setItem(hostKey, edit.profile_id);
        dirty = false;
        state = saved;
        edit = clone(saved.edit);
        await refresh();
    }

    function changeLine(action) {
        const line = active();
        const lines = edit.lines;
        if (action === 'add' || action === 'split') {
            const next = {id: 'extra-' + crypto.randomUUID(), role: '扩充', text: '', source_note: '',
                shot_ids: [], shots: [blank()], locks: []};
            if (action === 'split') {
                const at = $('#rm-text').selectionStart;
                if (!at || at >= line.text.length) return message('请先在口播中点选需要拆分的位置', true);
                next.text = line.text.slice(at);
                line.text = line.text.slice(0, at);
                next.source_note = line.source_note;
                next.shot_ids = [...line.shot_ids];
                next.role = line.role;
                if (shotIndex > 0) next.shots = line.shots.splice(shotIndex);
            }
            lines.splice(++part, 0, next);
            pendingOnly = false;
        } else if (action === 'merge') {
            const prev = lines[part - 1];
            if (prev.shots.length + line.shots.length > 12 || prev.text.length + line.text.length > 2000) {
                return message('合并后超过 12 个镜头或 2000 字，请先精简', true);
            }
            prev.shot_ids = [...new Set([...prev.shot_ids, ...line.shot_ids])];
            prev.text += line.text;
            prev.source_note = [...new Set([prev.source_note, line.source_note].filter(Boolean))].join(' ');
            prev.shots.push(...line.shots);
            lines.splice(part--, 1);
        } else if (action === 'remove') {
            lines.splice(part, 1);
            part = Math.min(part, lines.length - 1);
        } else {
            const dest = part + (action === 'up' ? -1 : 1);
            [lines[part], lines[dest]] = [lines[dest], lines[part]];
            part = dest;
        }
        changed();
        selectPart(part);
        if (action === 'add' || action === 'split') $('#rm-text').focus();
    }

    function changeShot(action, data) {
        const items = active().shots;
        if (action === 'mode') {
            if (data.mode === 'full') return replaceShot({presenter:'full'});
            shot().presenter = data.mode === 'hidden' ? 'hidden' : 'pip';
            if (data.mode !== 'hidden') shot().position = data.mode;
        } else if (action === 'remove-shot') {
            items.splice(shotIndex, 1);
            shotIndex = Math.min(shotIndex, items.length - 1);
        } else if (action === 'add-shot') {
            items.splice(++shotIndex, 0, blank());
        } else {
            const dest = shotIndex + (action === 'earlier' ? -1 : 1);
            [items[dest], items[shotIndex]] = [items[shotIndex], items[dest]];
            shotIndex = dest;
        }
        changed();
        selectPart(part, shotIndex);
    }

    function applyProposals(rows, style) {
        if (style) edit.writing = style;
        for (const row of rows) {
            const index = edit.lines.findIndex(line => line.id === row.id);
            if (index < 0) continue;
            let line = edit.lines[index];
            if (row.add_after) {
                line = {id:'extra-' + crypto.randomUUID(), role:'扩充', shot_ids:[], locks:[], shots:[blank()]};
                edit.lines.splice(index + 1, 0, line);
            }
            if (!line.locks.includes('text')) {
                line.text = row.text;
                line.source_note = row.source_note;
            }
            if (line.locks.includes('picture')) continue;
            const first = line.shots[0];
            if (row.presenter === 'full') line.shots[0] = {...blank(), weight:first.weight};
            else if (row.presenter) {
                first.presenter = row.presenter === 'hidden' ? 'hidden' : 'pip';
                if (first.presenter === 'pip') first.position = row.presenter;
            }
            if (row.need && first.kind === 'base' && row.presenter !== 'full') {
                first.kind = 'missing';
                first.need = row.need;
                if (first.presenter === 'full') first.presenter = 'pip';
            }
        }
        const start = edit.lines.findIndex(line => line.id === rows[0].id);
        pendingOnly = false;
        $('[data-do=pending]').setAttribute('aria-pressed', 'false');
        changed();
        selectPart(Math.max(0, start + (rows[0].add_after ? 1 : 0)));
        message(`已应用 ${rows.length} 项 · 待保存`);
    }

    function storyboard() {
        function locate(row) {
            pendingOnly = false;
            $('[data-do=pending]').setAttribute('aria-pressed', 'false');
            const i = edit.lines.findIndex(l => l.id === row.line_id);
            selectPart(i, row.index);
            if (row.interval) {
                panel = 'extract';
                showEditor();
                $('#rm-in').value = row.interval.start_sec;
                $('#rm-out').value = row.interval.end_sec;
                $('#rm-source').currentTime = row.interval.start_sec;
            }
            $(row.interval ? '#rm-in' : '#rm-draft').scrollIntoView({block:'center'});
        }
        const begin = () => run(async () => {
            stopMedia();
            await save();
            await window.openRemakeStoryboard({modal, endpoint, send, esc, thumbnail, edit, jump:locate,
                saved:row => run(async () => { await refresh(); locate(row); }, '载入新分镜…')});
        }, '在本机匹配整片画面…');
        if (dirty) return confirmAction('先保存当前分镜', '保存后匹配本稿和我的素材，确认选择才会替换画面。', '保存并继续', begin);
        begin();
    }

    function write() {
        const begin = () => run(async () => {
            stopMedia();
            await save();
            await window.openRemakeWriter({modal, api, send, endpoint, edit, part, esc, options, personal, apply:applyProposals});
        }, '读取口播打法与偏好…');
        if (dirty) return confirmAction('先保存当前分镜', '将以保存后的内容为准，改稿建议可逐项选择。', '保存并继续', begin);
        begin();
    }

    async function prepareRelease() {
        const panel = $('#rm-release');
        if (!panel.hidden) { panel.hidden = true; return; }
        const {accounts} = await api(endpoint + '/remake/accounts');
        panel.innerHTML = `<div class="rm-row"><h3>手动发布</h3>
            <a href="/publish-accounts" target="_blank" rel="noopener">管理账号</a>
            <a href="/publish-queue" target="_blank" rel="noopener">查看队列</a></div>` +
            (accounts.length ? `<div class="rm-row">
                <label>发布账号<select id="rm-account"><option value="">请选择</option>
                ${options(Object.fromEntries(accounts.map(a => [a.id,a.name])))}</select></label>
                <label>标题<input id="rm-post-title" value="${esc(edit.title)}" maxlength="160"></label>
                <label>定时（北京时间）<input id="rm-post-date" type="datetime-local"></label></div>
                <label class="rm-col">描述<textarea id="rm-post-description" rows="2" maxlength="1000"></textarea></label>
                <div class="rm-row"><label>标签<input id="rm-post-tags" maxlength="500" placeholder="用逗号分隔"></label>
                <small>不填时间将尽快发布。视频号会自动附上 AI 生成声明。</small>
                ${btn('enqueue', '加入发布队列', 'class="rm-primary"')}</div>` : '<p>暂无可发布视频的账号，请先到账号管理登录。</p>');
        panel.hidden = false;
    }

    function enqueue() {
        const account = $('#rm-account');
        const body = {version:state.version, confirm:true, account_id:account.value, title:$('#rm-post-title').value.trim(),
            description:$('#rm-post-description').value.trim(), tags:$('#rm-post-tags').value,
            scheduled_at:$('#rm-post-date').value, cut_digest:JSON.parse(job.qa_json).remake.cut_digest};
        if (!body.account_id || !body.title) return message('请先选择发布账号并填写标题', true);
        const when = body.scheduled_at ? '北京时间 ' + body.scheduled_at.replace('T', ' ') : '尽快';
        confirmAction('确认发布这版成片', '将通过「' + account.selectedOptions[0].text + '」' + when +
            '发布《' + body.title + '》。加入队列后可能自动发布。', '确认加入队列', () => run(async () => {
                await send(endpoint + '/remake/publish', body);
                $('#rm-release').innerHTML = '<div class="rm-row"><b>已加入发布队列</b><a href="/publish-queue" target="_blank" rel="noopener">查看队列</a></div>';
            }, '核对成片、使用范围和账号…'));
    }

    function produce(action) {
        const formal = action === 'export';
        const name = {preview:'生成样片', export:'正式导出', narrate:'配音试听'}[action];
        const note = formal ? '确认已看过当前样片。将使用所选形象与配音合成竖屏成片，默认生成或复用整条连续口型。完成质检后可手动发布。'
            : '将保存修改并按所选音色生成配音。系统会把口播文字交给配置的语音服务，克隆音色还会使用参考音频。' +
                (action === 'preview' ? '样片使用数字人定帧，不生成口型。' : '');
        confirmAction(name, note, formal ? '确认导出' : '开始制作', regional => run(async () => {
            stopMedia();
            await save();
            if (state.issues.length) {
                const index = edit.lines.findIndex(l => issues(l).length);
                if (index >= 0) selectPart(index);
                if (!edit.profile_id) $('#rm-settings').open = true;
                throw new Error('请先解决待确认项 · ' + state.issues[0].message);
            }
            message('正在' + name + '，请保持窗口打开…');
            const body = {action, version:state.version, preview_id:formal ? state.preview_id : ''};
            if (formal && regional) body.regional = true;
            await send(endpoint + '/remake/produce', body);
            await refresh();
        }, '核对分镜与素材…'), formal ? state.regional_parts : 0);
    }

    modal.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || busy) return;
        const data = button.dataset;
        const action = data.do;
        if (action === 'accept') {
            const next = afterConfirm;
            const regional = $('#rm-regional')?.checked;
            cancelConfirm();
            next(regional);
            return;
        }
        if (action === 'cancel') return cancelConfirm();
        if (action === 'close') return requestClose();
        if (action === 'library') return run(library, '读取参考库…');
        if (action === 'pick') return run(() => selectSource(data.id), '读取原片…');
        if (action === 'analyze') return run(async () => {
            await send(refs + '/start', {job_id:source.id, vision:false, resume:true});
            await selectSource(source.id);
        }, '启动本地拆解…');
        if (action === 'create') return run(create, '正在固定拆解版本…');
        if (action === 'hosts') return run(async () => {
            const value = $('#rm-host').value;
            await presenters();
            $('#rm-host').closest('.rm-row').outerHTML = hostControls(value);
            showPerson();
        }, '读取数字人…');
        if (!edit) return;
        if (data.part != null || data.segment != null) return selectPart(Number(data.part ?? data.segment));
        if (action === 'pending') {
            pendingOnly = !pendingOnly;
            button.setAttribute('aria-pressed', String(pendingOnly));
            showList();
        }
        if (action === 'seek') {
            stopMedia();
            $('#rm-source').currentTime = Number(data.time);
        }
        if (action === 'shot') return selectPart(part, Number(data.index));
        if (action === 'publish') return run(prepareRelease, '读取可用账号…');
        if (action === 'compare') return run(async () => {
            stopMedia();
            await window.openRemakeComparison({modal, api, endpoint, esc, options, job});
        }, '读取同原片成片与发布数据…');
        if (action === 'enqueue') return enqueue();
        if (action === 'duplicate') return confirmAction('另存一版',
            (dirty ? '会先保存当前修改。' : '') + '复制分镜、锁定项、当前使用的素材和有效的配音与口型。副本沿用本稿使用范围，须重新确认样片。原版成片和发布记录会保留。',
            '创建独立副本', () => run(async () => {
                stopMedia();
                await save();
                const result = await send(endpoint + '/remake/duplicate', {version: state.version});
                await openWork(result.job_id);
            }, '复制当前分镜与素材…'));
        if (readOnly) return;
        if (action === 'save') return run(save, '保存中…');
        if (action === 'write') return write();
        if (action === 'storyboard') return storyboard();
        if (action === 'styles') return run(async () => {
            stopMedia();
            await window.openRemakeStyles({modal, api, send, endpoint, edit, current:personal, esc, options,
                apply(row) {
                    personal = row;
                    edit.writing.style_id = row?.id || '';
                    if (row) edit.video_style = clone(row.video_style);
                    changed();
                    paint();
                    message(row ? '已应用画面样式 · 可按我的风格改稿，尚未保存' : '已移除口播风格 · 画面设置保留，尚未保存');
                }});
        }, '读取个人风格…');
        if (action === 'share-media' || action === 'find-media') {
            stopMedia();
            const weight = shot().weight / active().shots.reduce((n, s) => n + s.weight, 0);
            return window.openRemakeLibrary({modal, api, send, endpoint, version:state.version, esc, thumbnail,
                asset:action === 'share-media' ? assetOf(shot()) : null, trim:shot().trim_sec,
                query:shot().need || active().text || active().role,
                duration:sec(times()[part].duration * weight) || 0, apply:useAsset});
        }
        if (action === 'undo') return run(async () => {
            await send(endpoint + '/remake/undo', {version: state.version});
            await refresh();
        }, '撤销上次保存…');
        if (action === 'scope') {
            const values = rights();
            return confirmAction('更新使用范围', '更新后将清空撤销记录，撤回范围内的原文案会被移除，相关画面需替换。', '确认更新',
                () => run(async () => {
                    await send(endpoint + '/remake/rights', {version: state.version, rights: values}, 'PUT');
                    await refresh();
                }, '核对授权范围…'));
        }
        if (['narrate', 'preview', 'export'].includes(action)) return produce(action);
        if (action === 'lock') {
            const key = data.key;
            const old = state.edit.lines.find(l => l.id === active().id);
            const prev = active().locks.includes(key);
            const toggle = () => {
                active().locks = prev ? active().locks.filter(k => k !== key) : [...active().locks, key];
                changed();
                selectPart(part, shotIndex);
            };
            if (prev && old?.locks.includes(key)) {
                return confirmAction('解除锁定', '需要先保存解锁和当前修改，才能编辑原先锁定的部分。', '解锁并保存',
                    () => run(async () => { toggle(); await save(); }, '正在解锁…'));
            }
            return toggle();
        }
        if (action === 'copy') {
            const text = snap.utterances.filter(u => u.shot_ids.some(id => active().shot_ids.includes(id))).map(u => u.text).join('');
            const apply = () => { active().text = text; changed(); selectPart(part, shotIndex); };
            return active().text ? confirmAction('填入原片口播', '将替换这一段当前的口播。', '替换口播', apply) : apply();
        }
        if (action === 'remove') return confirmAction('移除此段', '移除后会跳过对应的原片镜头，注意检查前后衔接。', '确认移除', () => changeLine('remove'));
        if (['up','down','add','merge','split'].includes(action)) return changeLine(action);
        if (['earlier','later','add-shot','remove-shot','mode'].includes(action)) return changeShot(action, data);
        if (action === 'asset') return useAsset(pack.cutaway_assets[Number(data.index)]);
        if (action === 'base') return replaceShot({presenter:'hidden'});
        if (action === 'missing') return replaceShot({kind:'missing', need:'请补充' + active().role + '画面'});
        if (['images', 'extract'].includes(action)) {
            panel = panel === action ? '' : action;
            showEditor();
        }
        if (action === 'mark-in' || action === 'mark-out') {
            $(action === 'mark-in' ? '#rm-in' : '#rm-out').value = $('#rm-source').currentTime.toFixed(4);
            $('#rm-inspect').replaceChildren();
        }
        if (action === 'inspect') return run(async () => {
            stopMedia();
            const view = await send(endpoint + '/remake/inspect', {version:state.version, kind:'video',
                start_sec:$('#rm-in').valueAsNumber, end_sec:$('#rm-out').valueAsNumber});
            const panel = $('#rm-inspect');
            panel.innerHTML = `<small>截取后共 ${view.frames} 帧 · 点击放大，仍需回看关键动作</small>
                <div class="rm-samples">${view.samples.map(({frame, jpeg}) => {
                    const label = !frame ? '首帧' : frame === view.frames - 1 ? '尾帧' : '中间帧';
                    return btn('zoom', `<img alt="${label}" src="data:image/jpeg;base64,${esc(jpeg)}"><small>${label}</small>`,
                        'aria-label="放大' + label + '" aria-pressed="false"');
                }).join('')}</div>`;
            await Promise.all([...panel.querySelectorAll('img')].map(img => img.decode()));
            panel.scrollIntoView({block: 'nearest'});
        }, '在本机检查裁片画面…');
        if (action === 'zoom') {
            const zoom = button.getAttribute('aria-pressed') !== 'true';
            $('#rm-inspect').querySelectorAll('button').forEach(el => {
                el.setAttribute('aria-pressed', String(el === button && zoom));
                el.hidden = el !== button && zoom;
            });
            button.setAttribute('aria-label', (zoom ? '缩回' : '放大') + button.querySelector('img').alt);
            $('#rm-inspect').scrollIntoView({block: 'nearest'});
        }
        if (action === 'image' || action === 'video') return run(async () => {
            const result = await send(endpoint + '/remake/extract', {version:state.version, kind:action,
                start_sec:$('#rm-in').valueAsNumber, end_sec:$('#rm-out').valueAsNumber});
            useAsset(result.asset);
        }, '正在截取静音画面…');
        if (action === 'search') return run(async () => {
            query = $('#rm-search').value.trim();
            const result = await send(endpoint + '/remake/images', {query});
            hits = result.items;
            showEditor();
            message(result.note || `找到 ${hits.length} 张配图`);
        }, '查询图库…');
        if (action === 'choose-image') return replaceShot({kind:'image', image_id:hits[Number(data.index)].image_id});
    });

    modal.addEventListener('change', event => {
        const input = event.target;
        if (busy) return;
        if (input.id === 'rm-basis') $('#rm-rights').hidden = input.value === 'structure';
        if (input.id === 'rm-host') {
            showPerson();
            if (edit) {
                edit.profile_id = input.value;
                $('#rm-settings summary').textContent = '主播与样式 · ' + (selectedHost()?.name || '选择主播');
                changed();
                showDraft();
            }
        }
        if (input.files?.length) {
            const file = input.files[0];
            input.value = '';
            if (input.id === 'rm-relink') return run(async () => {
                await upload(endpoint + '/remake/source', 'file', file);
                $('#rm-lost').hidden = true;
                $('#rm-source').load();
                $('#rm-source').currentTime = fragments(active())[0]?.start_sec || 0;
                message('已核对原片，当前编辑保留');
            }, '核对原片文件…');
            if (input.id === 'rm-import') return run(async () => {
                const row = await upload(refs + '/upload', 'video', file);
                if (row.status === 'uploaded') await send(refs + '/start', {job_id: row.id, vision:false, resume:true});
                await selectSource(row.id);
            }, '保存视频并启动本地拆解…');
            if (input.id === 'rm-upload') return run(async () => {
                const result = await upload(endpoint + '/cutaway-assets', 'file', file);
                useAsset(result.asset);
            }, '导入本稿素材…');
        }
        if (!edit || readOnly) return;
        if (input.dataset.style) {
            edit.video_style[input.dataset.style] = input.value;
            changed();
        }
        if (input.dataset.origin) {
            active().shot_ids = [...modal.querySelectorAll('[data-origin]:checked')].map(el => el.dataset.origin);
            changed();
            selectPart(part, shotIndex);
        }
        if (input.id === 'rm-trim') showDraft();
    });

    modal.addEventListener('input', event => {
        const field = event.target;
        if (!edit || readOnly || busy) return;
        switch (field.id) {
            case 'rm-in':
            case 'rm-out': return $('#rm-inspect').replaceChildren();
            case 'rm-title': edit.title = field.value; break;
            case 'rm-target': edit.target_sec = field.valueAsNumber; break;
            case 'rm-strict': edit.strict_duration = field.checked; break;
            case 'rm-note': active().source_note = field.value; break;
            case 'rm-role': active().role = field.value; break;
            case 'rm-text': active().text = field.value; break;
            case 'rm-trim': shot().trim_sec = field.valueAsNumber; break;
            case 'rm-weight': shot().weight = field.valueAsNumber; break;
            case 'rm-licensed': shot().licensed = field.checked; break;
            case 'rm-need': shot().need = field.value; break;
            default: return;
        }
        changed();
        if (['rm-text', 'rm-role'].includes(field.id)) showList();
        if (['rm-text', 'rm-trim', 'rm-weight'].includes(field.id)) showShortage();
        if ($('#rm-card-text')) $('#rm-card-text').textContent = shot().need || active().text || '口播字卡';
    });
    return {open, start};
};
