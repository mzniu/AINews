(function () {
    let rulesState = { signal_lists: [] };
    let rulesDirty = false;

    const $ = (id) => document.getElementById(id);

    function escapeHtml(s) {
        return String(s ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function setRulesStatus(text, type) {
        const bar = $('scoringRulesStatusBar');
        if (!bar) return;
        bar.textContent = text || '';
        bar.className = 'status-bar' + (type ? ` ${type}` : '');
    }

    function parseTokens(raw) {
        return String(raw || '')
            .split(/[\n,，]/)
            .map((t) => t.trim())
            .filter(Boolean);
    }

    function tokensToText(tokens) {
        return (tokens || []).join('\n');
    }

    function showScoringSubpanel(name) {
        document.querySelectorAll('.scoring-subtab').forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.scoringSub === name);
        });
        ['overview', 'signals', 'preview'].forEach((key) => {
            const panel = $(`scoring-subpanel-${key}`);
            if (panel) panel.hidden = key !== name;
        });
        if (name === 'signals' && !rulesState.signal_lists.length) {
            loadScoringRulesSettings();
        }
    }

    function renderSignalLists() {
        const root = $('scoringSignalListsRoot');
        if (!root) return;
        root.innerHTML = (rulesState.signal_lists || []).map((row) => {
            const sourceLabel = row.source === 'local' ? 'local' : 'base';
            return `
            <div class="scoring-signal-block" data-signal-key="${escapeHtml(row.key)}">
                <div class="scoring-weight-head">
                    <strong>${escapeHtml(row.label)}</strong>
                    <span class="badge">${escapeHtml(sourceLabel)} · ${(row.values || []).length} 词</span>
                </div>
                <p class="hint">${escapeHtml(row.hint || '')}</p>
                <textarea class="form-control scoring-signal-textarea" rows="4"
                    data-signal-key="${escapeHtml(row.key)}">${escapeHtml(tokensToText(row.values))}</textarea>
            </div>`;
        }).join('');

        root.querySelectorAll('.scoring-signal-textarea').forEach((el) => {
            el.addEventListener('input', () => {
                rulesDirty = true;
                setRulesStatus('有未保存的词表修改', '');
            });
        });
    }

    function collectSignalPatch() {
        const patch = {};
        document.querySelectorAll('.scoring-signal-textarea').forEach((el) => {
            const key = el.dataset.signalKey;
            if (!key) return;
            patch[key] = parseTokens(el.value);
        });
        return patch;
    }

    async function loadScoringRulesSettings() {
        setRulesStatus('加载词表…', '');
        const resp = await fetch('/api/ingestion/scoring/rules');
        const data = await resp.json();
        if (!resp.ok || !data.success) {
            throw new Error(data.detail || '加载失败');
        }
        rulesState = data;
        rulesDirty = false;
        renderSignalLists();
        setRulesStatus('词表已加载', 'ok');
    }

    async function saveScoringRulesSettings() {
        const patch = collectSignalPatch();
        setRulesStatus('保存中…', '');
        const resp = await fetch('/api/ingestion/scoring/rules', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ patch }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
            throw new Error(data.detail || '保存失败');
        }
        rulesState = data;
        rulesDirty = false;
        renderSignalLists();
        setRulesStatus(data.message || '已保存', 'ok');
    }

    async function runScoringPreview() {
        const title = ($('scoringPreviewTitle')?.value || '').trim();
        const summary = ($('scoringPreviewSummary')?.value || '').trim();
        const out = $('scoringPreviewOutput');
        if (!title) {
            if (out) out.textContent = '请填写标题';
            return;
        }
        if (out) out.textContent = '试算中…';
        const resp = await fetch('/api/ingestion/scoring/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ title, summary }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
            if (out) out.textContent = data.detail || '试算失败';
            return;
        }
        if (out) {
            out.textContent = JSON.stringify(data.preview, null, 2);
        }
    }

    document.querySelectorAll('.scoring-subtab').forEach((btn) => {
        btn.addEventListener('click', () => {
            showScoringSubpanel(btn.dataset.scoringSub || 'overview');
        });
    });

    $('saveScoringRulesBtn')?.addEventListener('click', () => {
        saveScoringRulesSettings().catch((e) => setRulesStatus(e.message, 'error'));
    });
    $('reloadScoringRulesBtn')?.addEventListener('click', () => {
        loadScoringRulesSettings().catch((e) => setRulesStatus(e.message, 'error'));
    });
    $('runScoringPreviewBtn')?.addEventListener('click', () => {
        runScoringPreview().catch((e) => {
            const out = $('scoringPreviewOutput');
            if (out) out.textContent = e.message;
        });
    });

    window.loadScoringRulesSettings = loadScoringRulesSettings;
    window.scoringRulesDirty = () => rulesDirty;
})();
