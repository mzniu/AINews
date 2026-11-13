(function () {
    const packageHost = document.getElementById('package');
    const listHost = document.getElementById('work-list');
    const threadHost = document.getElementById('thread');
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

    function hanUnits(text) {
        let total = 0;
        for (const ch of String(text || '')) {
            const code = ch.codePointAt(0);
            if ((code >= 48 && code <= 57) || (code >= 65 && code <= 90) || (code >= 97 && code <= 122)) total += 0.5;
            else total += 1;
        }
        return total;
    }

    function lengthHint(field, value) {
        const limits = {main_line1: 20, main_line2: 12, sub_title: 15, sub_title2: 15};
        if (field === 'short_title' && [...String(value || '')].length > 16) return '短标题建议不超过 16 字';
        if (limits[field] && hanUnits(value) > limits[field]) return '超出建议长度，仍会保存';
        return '';
    }

    async function loadList() {
        const data = await api('/api/media-agent/works');
        listHost.innerHTML = '<button type="button" id="new-work">新建</button>' + (data.works || []).map((work) => (
            `<button type="button" class="work-link" data-id="${escapeText(work.id)}">${escapeText(work.title)} · ${escapeText(work.status_label)}</button>`
        )).join('');
        listHost.querySelector('#new-work').addEventListener('click', async () => {
            current = await api('/api/media-agent/works', {method: 'POST'});
            paint();
            loadList();
        });
        listHost.querySelectorAll('.work-link').forEach((button) => {
            button.addEventListener('click', () => openWork(button.dataset.id));
        });
    }

    async function openWork(id) {
        current = await api('/api/media-agent/works/' + encodeURIComponent(id));
        paint();
    }

    function starters() {
        packageHost.innerHTML = [
            '<p>把一篇资讯做成口播成片</p>',
            '<button type="button" id="start-library">从资讯库选一篇</button>',
            '<button type="button" id="start-hot">从热榜选一条</button>',
            '<button type="button" id="start-paste">粘贴链接</button>',
            '<div id="starter-results"></div>',
        ].join('');
        document.getElementById('start-library').addEventListener('click', showArticles);
        document.getElementById('start-hot').addEventListener('click', showHot);
        document.getElementById('start-paste').addEventListener('click', pasteLink);
    }

    async function ensureWork() {
        if (current) return current;
        current = await api('/api/media-agent/works', {method: 'POST'});
        return current;
    }

    async function showArticles() {
        const data = await api('/api/media-agent/articles');
        const host = document.getElementById('starter-results');
        host.innerHTML = (data.articles || []).map((article) => (
            `<button type="button" class="pick" data-id="${escapeText(article.id)}">${escapeText(article.title)}</button>`
        )).join('') || '<p>资讯库里还没有稿</p>';
        host.querySelectorAll('.pick').forEach((button) => {
            button.addEventListener('click', () => bindArticle(button.dataset.id));
        });
    }

    async function showHot() {
        const data = await api('/api/media-agent/hot');
        const host = document.getElementById('starter-results');
        host.innerHTML = (data.items || []).map((item) => `<p>${escapeText(item.title)}</p>`).join('') || '<p>热榜是空的</p>';
    }

    async function pasteLink() {
        const input = document.getElementById('draft');
        input.focus();
        input.placeholder = '粘贴链接后发送';
    }

    async function bindArticle(articleId) {
        const work = await ensureWork();
        current = await api('/api/media-agent/works/' + encodeURIComponent(work.id) + '/bind', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({article_id: articleId}),
        });
        paint();
        loadList();
    }

    function paint() {
        if (!current) {
            starters();
            threadHost.innerHTML = '';
            return;
        }
        document.getElementById('mode').value = current.mode || 'execute';
        threadHost.innerHTML = (current.messages || []).map((message) => (
            `<article class="ma-msg"><strong>${escapeText(message.role)}</strong><p>${escapeText(message.body)}</p></article>`
        )).join('');
        const draft = current.draft || {};
        const fields = [
            ['main_line1', '主标题第一行'],
            ['main_line2', '主标题第二行'],
            ['short_title', '短标题'],
            ['sub_title', '副标题'],
            ['sub_title2', '副标题第二行'],
            ['summary', '口播'],
            ['tags', '标签'],
            ['first_comment', '首评'],
        ];
        const edited = new Set(current.edited_fields || []);
        const action = current.render_action || {};
        const publish = action.publish_href
            ? `<a href="${escapeText(action.publish_href)}">去发布队列</a>`
            : '';
        packageHost.innerHTML = `
            <h2>${escapeText(current.title || '未选素材')}</h2>
            <p>${escapeText(current.status_label || '')}</p>
            ${fields.map(([key, label]) => `
                <label>${escapeText(label)}${edited.has(key) ? ' 已改' : ''}
                    <textarea data-field="${key}">${escapeText(draft[key] || '')}</textarea>
                    <span class="ma-hint" data-hint="${key}"></span>
                    <span class="ma-error" data-error="${key}"></span>
                </label>
            `).join('')}
            <p id="render-summary">${escapeText(action.summary || '')}</p>
            <button type="button" id="render-button" ${action.enabled ? '' : 'disabled'}>${escapeText(action.label || '同意并出片')}</button>
            <p id="render-reason">${escapeText(action.reason || '')}</p>
            ${publish}
            <p><button type="button" id="premium">用这篇做精品视频</button></p>
            <p><button type="button" id="draft-copy" ${current.can_draft ? '' : 'disabled'}>按这篇写文案</button></p>
        `;
        packageHost.querySelectorAll('textarea').forEach((input) => {
            input.addEventListener('blur', () => saveField(input));
        });
        const renderButton = document.getElementById('render-button');
        renderButton.addEventListener('click', async () => {
            current = await api('/api/media-agent/works/' + encodeURIComponent(current.id) + '/render', {method: 'POST'});
            paint();
        });
        document.getElementById('premium').addEventListener('click', openPremium);
        document.getElementById('draft-copy').addEventListener('click', () => send('按这篇写文案'));
    }

    async function saveField(input) {
        const field = input.dataset.field;
        const hint = packageHost.querySelector(`[data-hint="${field}"]`);
        const error = packageHost.querySelector(`[data-error="${field}"]`);
        if (hint) hint.textContent = lengthHint(field, input.value);
        if (!current.article_id) return;
        try {
            await api('/api/ingestion/articles/' + encodeURIComponent(current.article_id) + '/video-draft', {
                method: 'PATCH',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({[field]: input.value}),
            });
            current = await api('/api/media-agent/works/' + encodeURIComponent(current.id) + '/edited-fields', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({field: field}),
            });
            if (error) error.textContent = '';
        } catch (err) {
            if (error) error.textContent = err.detail || err.message;
        }
    }

    async function openPremium() {
        if (!current || !current.article_id) return;
        const res = await api('/api/premium-videos', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({article_id: current.article_id}),
        });
        window.location.href = '/premium-video/' + encodeURIComponent(res.job_id);
    }

    async function send(text) {
        if (/^https?:\/\//i.test(text)) {
            const work = await ensureWork();
            try {
                current = await api('/api/media-agent/paste', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({url: text, work_id: work.id}),
                });
            } catch (error) {
                threadHost.insertAdjacentHTML('beforeend', `<p>${escapeText(error.detail || error.message)}</p>`);
                return;
            }
            paint();
            loadList();
            return;
        }
        const work = await ensureWork();
        const mode = document.getElementById('mode').value;
        await api('/api/media-agent/works/' + encodeURIComponent(work.id) + '/mode', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({mode: mode}),
        });
        current = await api('/api/media-agent/works/' + encodeURIComponent(work.id) + '/messages', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({text: text}),
        });
        paint();
    }

    document.getElementById('composer').addEventListener('submit', (event) => {
        event.preventDefault();
        const input = document.getElementById('draft');
        const text = input.value.trim();
        if (!text) return;
        input.value = '';
        send(text);
    });
    document.getElementById('stop').addEventListener('click', async () => {
        if (!current) return;
        current = await api('/api/media-agent/works/' + encodeURIComponent(current.id) + '/stop', {method: 'POST'});
    });

    const params = new URLSearchParams(location.search);
    loadList().then(() => {
        if (params.get('work')) return openWork(params.get('work'));
        starters();
    });
})();
