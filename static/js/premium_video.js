(function () {
    const jobId = decodeURIComponent(location.pathname.split('/').filter(Boolean).pop() || '');

    function stageName(stage) {
        return {plan: '计划', narration: '配音', avatar: '数字人', render: '成片'}[stage] || stage;
    }

    function renderCard(raw) {
        if (!raw) return '';
        let card = raw;
        try { card = JSON.parse(raw); } catch (e) { /* keep text */ }
        const text = typeof card === 'string' ? card : JSON.stringify(card, null, 2);
        return `<div class="pv-card">${text.replace(/[&<>]/g, (ch) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;'}[ch]))}</div>`;
    }

    function paint(payload) {
        const job = payload.job || {};
        document.querySelectorAll('.pv-stage').forEach((node) => {
            node.classList.toggle('active', node.dataset.stage === job.stage);
        });
        const thread = document.getElementById('thread');
        thread.innerHTML = (payload.messages || []).map((message) => (
            `<article class="pv-msg ${message.role === 'user' ? 'user' : 'agent'}">`
            + `<div>${message.body || ''}</div>`
            + renderCard(message.card_json)
            + `</article>`
        )).join('');
        const agree = document.getElementById('agree');
        agree.disabled = payload.agree_enabled === false;
        agree.dataset.stage = stageName(job.stage);
        thread.scrollTop = thread.scrollHeight;
    }

    async function load() {
        const response = await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}`);
        if (!response.ok) return;
        paint(await response.json());
    }

    async function send(text) {
        const response = await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}/messages`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({text}),
        });
        if (response.status === 409) {
            await new Promise((resolve) => setTimeout(resolve, 1500));
            return send(text);
        }
        document.getElementById('draft').value = '';
        await load();
    }

    document.getElementById('composer').addEventListener('submit', (event) => {
        event.preventDefault();
        const text = document.getElementById('draft').value;
        if (text.trim()) send(text);
    });

    document.getElementById('agree').addEventListener('click', async () => {
        await fetch(`/api/premium-videos/${encodeURIComponent(jobId)}/agree`, {method: 'POST'});
        await load();
    });

    load();
})();
