(function () {
    const packageHost = document.getElementById('package');
    const listHost = document.getElementById('work-list');
    const threadHost = document.getElementById('thread');
    const WORK_KEY = 'ainews-media-agent-work';
    let current = null;

    function escapeText(value) {
        return String(value || '').replace(/[&<>]/g, (ch) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[ch]));
    }

    async function api(url, options) {
        const response = await fetch(url, options);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const error = new Error(data.detail || '请求失败');
            error.detail = data.detail || '请求失败';
            throw error;
        }
        return data;
    }

    function remember(id) {
        if (id) sessionStorage.setItem(WORK_KEY, id);
    }

    function bootWorkId() {
        const fromUrl = new URLSearchParams(location.search).get('work');
        if (fromUrl) {
            remember(fromUrl);
            return fromUrl;
        }
        return sessionStorage.getItem(WORK_KEY) || '';
    }

    function statusClass(status) {
        if (status === 'ready') return 'is-ready';
        if (status === 'qa_failed' || status === 'abandoned') return 'is-failed';
        if (status === 'active') return 'is-rendering';
        return '';
    }

    function planLines() {
        try {
            const plan = JSON.parse((current && current.job && current.job.plan_json) || '{}');
            return Array.isArray(plan.lines) ? plan.lines : [];
        } catch (error) {
            return [];
        }
    }

    async function loadList() {
        const data = await api('/api/premium-videos/works');
        const works = data.works || [];
        const activeId = current && current.id;
        listHost.innerHTML = (works.length ? '' : '<p class="ma-note">还没有作品。</p>')
            + works.map((work) => {
                const stage = work.status === 'active' ? ' · ' + (work.stage_label || '') : '';
                return `<button type="button" class="work-link${work.id === activeId ? ' is-active' : ''}" data-id="${escapeText(work.id)}" ${work.id === activeId ? 'aria-current="true"' : ''}>
                    <span>${escapeText(work.title)}</span>
                    <small class="ma-status ${statusClass(work.status)}">${escapeText(work.status_label || '')}${escapeText(stage)}</small>
                </button>`;
            }).join('');
        listHost.querySelectorAll('.work-link').forEach((button) => {
            button.addEventListener('click', () => openWork(button.dataset.id));
        });
    }

    async function openWork(id) {
        remember(id);
        const data = await api('/api/premium-videos/' + encodeURIComponent(id));
        current = {
            id: data.job.id,
            job: data.job,
            agree_enabled: data.agree_enabled,
            profiles: data.profiles || [],
            messages: data.messages || [],
        };
        const mode = document.getElementById('mode');
        if (mode && data.job.mode) mode.value = data.job.mode;
        paint();
        loadList();
    }

    function starters() {
        packageHost.innerHTML = `<p>把一篇资讯做成成片</p>
            <button type="button" id="start-library">从资讯库选一篇</button>
            <button type="button" id="start-hot">从热榜选一条</button>
            <button type="button" id="start-paste">粘贴链接</button>
            <div id="starter-results"></div>`;
        threadHost.innerHTML = '<div class="ma-empty"><strong>对话会写在这里</strong><p>先在右边选定一篇资讯。计划模式只改计划，执行模式才会配音和出片。</p></div>';
        document.getElementById('start-library').addEventListener('click', showArticles);
        document.getElementById('start-hot').addEventListener('click', showHot);
        document.getElementById('start-paste').addEventListener('click', () => document.getElementById('draft').focus());
    }

    async function showArticles() {
        const data = await api('/api/media-agent/articles');
        const host = document.getElementById('starter-results');
        host.innerHTML = (data.articles || []).map((article) => (
            `<button type="button" class="pick" data-id="${escapeText(article.id)}">${escapeText(article.title)}</button>`
        )).join('') || '<p class="ma-note">没有可选的资讯。</p>';
        host.querySelectorAll('.pick').forEach((button) => {
            button.addEventListener('click', () => chooseArticle(button.dataset.id));
        });
    }

    async function showHot() {
        const data = await api('/api/media-agent/hot');
        const host = document.getElementById('starter-results');
        host.innerHTML = (data.items || []).map((item) => (
            `<button type="button" class="pick" data-title="${escapeText(item.title)}">${escapeText(item.title)}</button>`
        )).join('') || '<p class="ma-note">热榜是空的。</p>';
        host.querySelectorAll('.pick').forEach((button) => {
            button.addEventListener('click', async () => {
                const found = await api('/api/media-agent/articles?q=' + encodeURIComponent(button.dataset.title));
                const articles = found.articles || [];
                if (articles.length === 1) chooseArticle(articles[0].id);
                else host.innerHTML = articles.map((article) => (
                    `<button type="button" class="pick" data-id="${escapeText(article.id)}">${escapeText(article.title)}</button>`
                )).join('') || '<p class="ma-note">没有对应资讯。</p>';
                host.querySelectorAll('.pick').forEach((next) => {
                    next.addEventListener('click', () => chooseArticle(next.dataset.id));
                });
            });
        });
    }

    async function chooseArticle(articleId) {
        const created = await api('/api/premium-videos', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({article_id: articleId}),
        });
        await openWork(created.job_id);
    }

    function paint() {
        if (!current) {
            starters();
            return;
        }
        const job = current.job;
        threadHost.innerHTML = (current.messages || []).map((message) => (
            `<article class="ma-msg is-${escapeText(message.role)}"><strong>${message.role === 'user' ? '你' : 'Agent'}</strong><p>${escapeText(message.body)}</p></article>`
        )).join('') || '<div class="ma-empty"><p>说一句，导演会改计划。</p></div>';
        const lines = planLines();
        const profiles = current.profiles || [];
        packageHost.innerHTML = `<div class="ma-package-head"><h2>${escapeText(job.entry_article_id ? '当前作品' : '未选素材')}</h2><span class="ma-status ${statusClass(job.status)}">${escapeText(job.stage || '')}</span></div>
            <label class="ma-field">主播方案
                <select id="profile">${profiles.map((profile) => `<option value="${escapeText(profile.id)}" ${profile.id === job.profile_id ? 'selected' : ''}>${escapeText(profile.name)}</option>`).join('')}<option value="">不选</option></select>
            </label>
            ${lines.map((line, index) => `<label class="ma-field">第 ${index + 1} 句
                <textarea id="line-${index}" data-index="${index}">${escapeText(line.text || '')}</textarea>
                <span class="ma-error" id="line-error-${index}" role="alert"></span>
            </label>`).join('')}
            <p class="ma-note" id="render-reason"></p>
            ${job.video_url ? `<video controls src="${escapeText(job.video_url)}"></video>` : ''}
            <div class="ma-actions">
                <button type="button" class="ma-btn ma-btn-primary" id="agree" ${current.agree_enabled ? '' : 'disabled'}>同意</button>
                <button type="button" class="ma-btn" id="abandon">放弃</button>
            </div>`;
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
        packageHost.querySelectorAll('textarea').forEach((field) => {
            field.addEventListener('change', () => saveLines(field));
        });
        document.getElementById('agree').addEventListener('click', agree);
        document.getElementById('abandon').addEventListener('click', abandon);
    }

    async function saveLines(field) {
        const lines = planLines().map((line, index) => {
            const editor = document.getElementById('line-' + index);
            return Object.assign({}, line, {text: editor ? editor.value : line.text});
        });
        const profile = document.getElementById('profile');
        try {
            await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/plan', {
                method: 'PUT',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({profile_id: profile ? profile.value : '', lines: lines}),
            });
            await openWork(current.id);
        } catch (error) {
            const slot = document.getElementById('line-error-' + field.dataset.index);
            if (slot) slot.textContent = error.detail || error.message;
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

    async function send(text) {
        const cleaned = String(text || '').trim();
        if (!cleaned) return;
        if (/^https?:\/\//i.test(cleaned)) {
            const data = await api('/api/media-agent/paste', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({url: cleaned}),
            });
            await openWork(data.job_id);
            return;
        }
        if (!current) return;
        const mode = document.querySelector('#composer select').value;
        await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/mode', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({mode: mode}),
        });
        const data = await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/messages', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({text: cleaned}),
        });
        current.messages = (current.messages || []).concat([{role: 'user', body: cleaned}, data.message]);
        await openWork(current.id);
    }

    document.getElementById('mode').addEventListener('change', () => {
        const button = document.getElementById('agree');
        if (!button) return;
        const planning = document.getElementById('mode').value === 'plan';
        button.disabled = planning || !(current && current.agree_enabled);
    });

    document.getElementById('composer').addEventListener('submit', (event) => {
        event.preventDefault();
        const input = document.getElementById('draft');
        const text = input.value;
        input.value = '';
        send(text).catch((error) => {
            threadHost.insertAdjacentHTML('beforeend', `<p class="ma-error" role="alert">${escapeText(error.detail || error.message)}</p>`);
        });
    });

    const boot = bootWorkId();
    if (boot) openWork(boot).catch(() => starters());
    else starters();
    loadList().catch(() => {});
})();
