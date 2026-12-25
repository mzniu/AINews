(function () {
    const state = {
        providers: {},
        language_presets: [],
        vision_presets: [],
        speech_presets: [],
        defaults: {},
        language: { active_id: null, profiles: [] },
        vision: { active_id: null, profiles: [] },
        speech: { active_id: null, profiles: [] },
    };

    const KIND_CONTAINERS = {
        language: 'languageProfiles',
        vision: 'visionProfiles',
        speech: 'speechProfiles',
    };

    const $ = (id) => document.getElementById(id);

    function setStatus(text, type = '') {
        const bar = $('statusBar') || $('modelsStatusBar');
        if (!bar) return;
        bar.textContent = text;
        bar.className = 'status-bar' + (type ? ` ${type}` : '');
    }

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

    function providerBaseUrl(provider) {
        return (state.providers[provider] || {}).default_base_url || 'https://api.deepseek.com';
    }

    function newProfileId(prefix) {
        return `${prefix}_${Date.now().toString(36)}`;
    }

    function profileFromPreset(preset, kind) {
        const defaults = (state.defaults[kind] || {});
        return {
            id: preset.id || newProfileId(kind),
            display_name: preset.display_name || preset.model,
            provider: preset.provider || 'deepseek',
            base_url: providerBaseUrl(preset.provider),
            model: preset.model,
            api_key: '',
            api_key_masked: '',
            max_tokens: defaults.max_tokens || (kind === 'vision' ? 2048 : 8192),
            temperature: defaults.temperature ?? (kind === 'vision' ? 0.3 : 0.7),
            enabled: true,
        };
    }

    function emptyProfile(kind) {
        const defaults = (state.defaults[kind] || {});
        return {
            id: newProfileId(kind),
            display_name: kind === 'vision' ? '新视觉模型' : kind === 'speech' ? '阿里 Fun-ASR' : '新语言模型',
            provider: kind === 'speech' ? 'qwen' : 'deepseek',
            base_url: providerBaseUrl(kind === 'speech' ? 'qwen' : 'deepseek'),
            model: kind === 'vision' ? 'qwen-vl-max' : kind === 'speech' ? 'fun-asr-flash' : 'deepseek-chat',
            api_key: '',
            api_key_masked: '',
            max_tokens: defaults.max_tokens || (kind === 'vision' ? 2048 : 8192),
            temperature: defaults.temperature ?? (kind === 'vision' ? 0.3 : 0.7),
            enabled: true,
        };
    }

    function renderProfileCard(kind, profile, index) {
        const section = state[kind];
        const isActive = section.active_id === profile.id;
        const providerOptions = Object.entries(state.providers)
            .map(([id, meta]) => `<option value="${id}" ${profile.provider === id ? 'selected' : ''}>${meta.label || id}</option>`)
            .join('');

        return `
        <div class="profile-card ${isActive ? 'active' : ''}" data-kind="${kind}" data-index="${index}">
            <div class="profile-card-head">
                <h3>${escapeHtml(profile.display_name || profile.model)}</h3>
                <div>
                    ${isActive ? '<span class="badge badge-active">当前使用</span>' : ''}
                    ${profile.enabled ? '' : '<span class="badge badge-disabled">已停用</span>'}
                    <button type="button" class="btn btn-outline btn-sm set-active-btn">设为当前</button>
                    <button type="button" class="btn btn-danger btn-sm remove-btn">删除</button>
                </div>
            </div>
            <div class="form-grid">
                <div>
                    <label class="field-label">显示名称</label>
                    <input class="form-control" data-field="display_name" value="${escapeAttr(profile.display_name || '')}">
                </div>
                <div>
                    <label class="field-label">提供商</label>
                    <select class="form-control" data-field="provider">${providerOptions}</select>
                </div>
                <div>
                    <label class="field-label">模型 ID</label>
                    <input class="form-control" data-field="model" value="${escapeAttr(profile.model || '')}">
                </div>
                <div>
                    <label class="field-label">API Base URL</label>
                    <input class="form-control" data-field="base_url" value="${escapeAttr(profile.base_url || '')}">
                </div>
                <div>
                    <label class="field-label">API Key ${profile.api_key_masked ? `(已保存 ${escapeHtml(profile.api_key_masked)})` : ''}</label>
                    <input class="form-control" data-field="api_key" type="password" placeholder="留空则保留已保存的密钥" value="">
                </div>
                <div>
                    <label class="field-label">Max Tokens</label>
                    <input class="form-control" data-field="max_tokens" type="number" min="1" value="${Number(profile.max_tokens) || 8192}">
                </div>
                <div>
                    <label class="field-label">Temperature</label>
                    <input class="form-control" data-field="temperature" type="number" min="0" max="2" step="0.1" value="${Number(profile.temperature ?? 0.7)}">
                </div>
                <div>
                    <label class="field-label">启用</label>
                    <select class="form-control" data-field="enabled">
                        <option value="true" ${profile.enabled !== false ? 'selected' : ''}>是</option>
                        <option value="false" ${profile.enabled === false ? 'selected' : ''}>否</option>
                    </select>
                </div>
            </div>
        </div>`;
    }

    function renderSection(kind) {
        const container = $(KIND_CONTAINERS[kind]);
        if (!container) return;
        const profiles = state[kind].profiles || [];
        if (!profiles.length) {
            container.innerHTML = '<p class="hint">暂无配置，请从预设添加或自定义。</p>';
            return;
        }
        container.innerHTML = profiles.map((p, i) => renderProfileCard(kind, p, i)).join('');
        bindProfileEvents(kind);
    }

    function bindProfileEvents(kind) {
        const container = $(KIND_CONTAINERS[kind]);
        if (!container) return;
        container.querySelectorAll('.profile-card').forEach((card) => {
            const index = Number(card.dataset.index);
            const providerEl = card.querySelector('[data-field="provider"]');
            let previousProvider = state[kind].profiles[index].provider;
            card.querySelectorAll('[data-field]').forEach((el) => {
                if (el === providerEl) return;
                el.addEventListener('change', () => readProfileFromDom(kind, index, card));
                el.addEventListener('input', () => readProfileFromDom(kind, index, card));
            });
            if (providerEl) {
                providerEl.addEventListener('change', () => {
                    handleProviderChange(kind, index, card, providerEl.value, previousProvider);
                    previousProvider = providerEl.value;
                });
            }
            card.querySelector('.set-active-btn').addEventListener('click', () => {
                state[kind].active_id = state[kind].profiles[index].id;
                renderSection(kind);
            });
            card.querySelector('.remove-btn').addEventListener('click', () => {
                const removed = state[kind].profiles.splice(index, 1)[0];
                if (state[kind].active_id === removed.id) {
                    state[kind].active_id = state[kind].profiles[0]?.id || null;
                }
                renderSection(kind);
            });
        });
    }

    function readProfileFromDom(kind, index, card) {
        const profile = state[kind].profiles[index];
        card.querySelectorAll('[data-field]').forEach((el) => {
            const field = el.dataset.field;
            if (field === 'enabled') {
                profile.enabled = el.value === 'true';
            } else if (field === 'max_tokens') {
                profile.max_tokens = Number(el.value) || 8192;
            } else if (field === 'temperature') {
                profile.temperature = Number(el.value);
            } else if (field === 'api_key') {
                profile.api_key = el.value;
            } else {
                profile[field] = el.value;
            }
        });
    }

    function handleProviderChange(kind, index, card, newProvider, previousProvider) {
        const profile = state[kind].profiles[index];
        const baseInput = card.querySelector('[data-field="base_url"]');
        const currentUrl = (baseInput?.value || profile.base_url || '').trim();
        const prevDefault = providerBaseUrl(previousProvider || profile.provider);
        const shouldAutofill = !currentUrl || currentUrl === prevDefault;
        profile.provider = newProvider;
        if (shouldAutofill) {
            const nextUrl = providerBaseUrl(newProvider);
            profile.base_url = nextUrl;
            if (baseInput) baseInput.value = nextUrl;
        } else {
            profile.base_url = currentUrl;
            if (baseInput) baseInput.value = currentUrl;
        }
    }

    function fillPresetSelects() {
        const langSel = $('languagePresetSelect');
        const visSel = $('visionPresetSelect');
        langSel.innerHTML = state.language_presets.map((p) =>
            `<option value="${p.id}">${escapeHtml(p.display_name)} (${p.model})</option>`
        ).join('');
        visSel.innerHTML = state.vision_presets.map((p) =>
            `<option value="${p.id}">${escapeHtml(p.display_name)} (${p.model})</option>`
        ).join('');
        const speechSel = $('speechPresetSelect');
        if (speechSel) {
            speechSel.innerHTML = (state.speech_presets || []).map((p) =>
                `<option value="${p.id}">${escapeHtml(p.display_name)} (${p.model})</option>`
            ).join('');
        }
    }

    function addFromPreset(kind) {
        const presets = kind === 'language' ? state.language_presets : kind === 'speech' ? state.speech_presets : state.vision_presets;
        const sel = kind === 'language' ? $('languagePresetSelect') : kind === 'speech' ? $('speechPresetSelect') : $('visionPresetSelect');
        const preset = presets.find((p) => p.id === sel.value) || presets[0];
        if (!preset) return;
        const profile = profileFromPreset(preset, kind);
        if (kind === 'speech') {
            const qwen = (state.vision.profiles || []).find((p) => p.provider === 'qwen' && p.api_key);
            if (qwen && qwen.api_key) profile.api_key = qwen.api_key;
        }
        state[kind].profiles.push(profile);
        if (!state[kind].active_id) state[kind].active_id = profile.id;
        renderSection(kind);
    }

    function addCustom(kind) {
        const profile = emptyProfile(kind);
        state[kind].profiles.push(profile);
        if (!state[kind].active_id) state[kind].active_id = profile.id;
        renderSection(kind);
    }

    function profilePayload(p, kind) {
        return {
            id: p.id,
            display_name: p.display_name,
            provider: p.provider,
            base_url: p.base_url,
            model: p.model,
            api_key: p.api_key || undefined,
            max_tokens: Number(p.max_tokens) || (kind === 'language' ? 8192 : 2048),
            temperature: Number(p.temperature ?? (kind === 'language' ? 0.7 : 0.3)),
            enabled: p.enabled !== false,
        };
    }

    function collectPayload() {
        ['language', 'vision', 'speech'].forEach((kind) => {
            const container = $(KIND_CONTAINERS[kind]);
            if (!container) return;
            container.querySelectorAll('.profile-card').forEach((card) => {
                readProfileFromDom(kind, Number(card.dataset.index), card);
            });
        });
        return {
            version: 1,
            language: {
                active_id: state.language.active_id,
                profiles: (state.language.profiles || []).map((p) => profilePayload(p, 'language')),
            },
            vision: {
                active_id: state.vision.active_id,
                profiles: (state.vision.profiles || []).map((p) => profilePayload(p, 'vision')),
            },
            speech: {
                active_id: state.speech.active_id,
                profiles: (state.speech.profiles || []).map((p) => profilePayload(p, 'speech')),
            },
        };
    }

    function applyConfig(data) {
        state.providers = data.providers || {};
        state.language_presets = data.language_presets || [];
        state.vision_presets = data.vision_presets || [];
        state.speech_presets = data.speech_presets || [];
        state.defaults = data.defaults || {};
        state.language = data.language || { active_id: null, profiles: [] };
        state.vision = data.vision || { active_id: null, profiles: [] };
        state.speech = data.speech || { active_id: null, profiles: [] };
        fillPresetSelects();
        renderSection('language');
        renderSection('vision');
        renderSection('speech');
    }

    async function loadConfig() {
        setStatus('加载中…');
        const data = await api('/api/models/config');
        applyConfig(data);
        setStatus(data.has_local_file ? '已加载本地配置' : '使用默认模板（尚未保存本地配置）', 'ok');
    }

    async function saveConfig() {
        setStatus('保存中…');
        const payload = collectPayload();
        const data = await api('/api/models/config', {
            method: 'PUT',
            body: JSON.stringify(payload),
        });
        applyConfig(data);
        setStatus('配置已保存', 'ok');
    }

    async function testModel(kind) {
        const path = kind === 'language' ? '/api/models/test/language' : kind === 'speech' ? '/api/models/test/speech' : '/api/models/test/vision';
        setStatus('测试中…');
        if (kind !== 'speech') {
            await saveConfig();
        }
        const data = await api(path, { method: 'POST' });
        setStatus(data.message + (data.reply ? ` · 回复: ${data.reply}` : ''), data.success ? 'ok' : 'error');
        if (kind === 'speech') await loadFunAsrStatus();
    }

    let funAsrPoll = null;

    function funAsrLabel(data) {
        const map = {
            missing: '未下载',
            installing: '正在下载',
            ready: '已下载，待测试',
            enabled: '已启用',
            failed: '失败',
        };
        const st = map[data.status] || data.status || '未知';
        if (data.status === 'installing') {
            const pct = Number(data.percent) || 0;
            return `状态：${st} ${pct}% · ${data.step || '准备中'}（请保持本页打开）`;
        }
        const extra = data.progress || data.error || '';
        return `状态：${st}${extra ? ` · ${extra}` : ''}（模型 ${data.model_id || 'Fun-ASR-Nano'}，不随安装包分发）`;
    }

    function renderFunAsrProgress(data) {
        const wrap = $('funAsrProgressWrap');
        if (!wrap) return;
        const show = data.status === 'installing' || data.status === 'failed';
        wrap.hidden = !show;
        if (!show) return;
        const pct = Math.max(0, Math.min(100, Number(data.percent) || 0));
        const pctEl = $('funAsrPercent');
        const fill = $('funAsrBarFill');
        const bar = $('funAsrBar');
        const stepLabel = $('funAsrStepLabel');
        const detail = $('funAsrDetail');
        const list = $('funAsrStepList');
        if (pctEl) pctEl.textContent = `${pct}%`;
        if (fill) fill.style.width = `${pct}%`;
        if (bar) bar.setAttribute('aria-valuenow', String(pct));
        if (stepLabel) {
            const idx = Number(data.step_index) || 0;
            const total = Number(data.step_total) || 0;
            stepLabel.textContent = total
                ? `第 ${Math.min(idx + 1, total)} / ${total} 步 · ${data.step || ''}`
                : (data.step || '');
        }
        if (detail) detail.textContent = data.detail || data.progress || data.error || '';
        if (list) {
            const steps = Array.isArray(data.steps) && data.steps.length
                ? data.steps
                : [];
            list.innerHTML = steps.map((s) => {
                const mark = s.state === 'done' ? '✓' : s.state === 'active' ? '▶' : '○';
                return `<li class="${escapeHtml(s.state || 'pending')}">${mark} ${escapeHtml(s.label || '')}</li>`;
            }).join('');
        }
    }

    async function loadFunAsrStatus() {
        const el = $('funAsrStatus');
        const dl = $('downloadFunAsrBtn');
        const testBtn = $('testSpeechBtn');
        if (!el) return;
        const data = await api('/api/models/speech/local');
        el.textContent = funAsrLabel(data);
        renderFunAsrProgress(data);
        if (dl) {
            dl.disabled = data.status === 'installing';
            dl.textContent = data.status === 'failed' ? '重新下载' : '下载模型';
        }
        const cancelBtn = $('cancelFunAsrBtn');
        if (cancelBtn) {
            cancelBtn.hidden = data.status !== 'installing';
            cancelBtn.disabled = data.status !== 'installing';
        }
        if (testBtn) testBtn.disabled = data.status === 'installing' || data.status === 'missing';
        if (data.status === 'installing') {
            if (!funAsrPoll) {
                funAsrPoll = setInterval(() => {
                    loadFunAsrStatus().catch(() => {});
                }, 800);
            }
        } else if (funAsrPoll) {
            clearInterval(funAsrPoll);
            funAsrPoll = null;
        }
    }

    async function downloadFunAsr() {
        setStatus('开始下载本地 Fun-ASR…');
        const data = await api('/api/models/speech/local/install', { method: 'POST' });
        setStatus('下载已开始，请保持本页打开', 'ok');
        await loadFunAsrStatus();
        return data;
    }

    async function cancelFunAsr() {
        setStatus('正在取消下载…');
        await api('/api/models/speech/local/cancel', { method: 'POST' });
        setStatus('已取消，可重新下载', 'ok');
        await loadFunAsrStatus();
    }

    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, (c) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        })[c]);
    }

    function escapeAttr(s) {
        return escapeHtml(s).replace(/"/g, '&quot;');
    }

    $('addLanguagePresetBtn').addEventListener('click', () => addFromPreset('language'));
    $('addVisionPresetBtn').addEventListener('click', () => addFromPreset('vision'));
    $('downloadFunAsrBtn')?.addEventListener('click', () => downloadFunAsr().catch((e) => setStatus(e.message, 'error')));
    $('cancelFunAsrBtn')?.addEventListener('click', () => cancelFunAsr().catch((e) => setStatus(e.message, 'error')));
    $('addLanguageBtn').addEventListener('click', () => addCustom('language'));
    $('addVisionBtn').addEventListener('click', () => addCustom('vision'));
    $('saveBtn')?.addEventListener('click', () => saveConfig().catch((e) => setStatus(e.message, 'error')));
    $('reloadBtn')?.addEventListener('click', () => loadConfig().catch((e) => setStatus(e.message, 'error')));
    $('saveModelsBtn')?.addEventListener('click', () => saveConfig().catch((e) => setStatus(e.message, 'error')));
    $('reloadModelsBtn')?.addEventListener('click', () => loadConfig().catch((e) => setStatus(e.message, 'error')));
    $('testLanguageBtn').addEventListener('click', () => testModel('language').catch((e) => setStatus(e.message, 'error')));
    $('testVisionBtn').addEventListener('click', () => testModel('vision').catch((e) => setStatus(e.message, 'error')));
    $('testSpeechBtn')?.addEventListener('click', () => testModel('speech').catch((e) => setStatus(e.message, 'error')));

    let musetalkPoll = null;

    function musetalkStatusText(data) {
        const env = data.python_env || {};
        if (env.status === 'installing') return env.progress || '正在准备 Python 环境…';
        if (data.ready) return 'MuseTalk 已初始化，数字人页可以使用这套口型引擎。';
        if (env.status === 'failed') return env.error || env.progress || 'Python 环境准备失败';
        if (env.status === 'ready') {
            const reason = data.reason ? `${data.reason} ` : '';
            return `${reason}${env.progress || 'Python 环境已准备好。'}`;
        }
        return data.reason || '尚未初始化';
    }

    async function loadMusetalk() {
        const status = $('musetalkStatus');
        if (!status) return;
        const data = await api('/api/models/lipsync/musetalk');
        const root = $('musetalkRoot');
        const python = $('musetalkPython');
        const env = data.python_env || {};
        if (root && document.activeElement !== root) root.value = data.root || data.resolved_root || data.default_root || '';
        if (python && document.activeElement !== python) {
            python.value = data.python || data.resolved_python || env.target || '';
        }
        status.textContent = musetalkStatusText(data);
        const prepare = $('prepareMusetalkPythonBtn');
        if (prepare) {
            prepare.disabled = env.status === 'installing';
            prepare.textContent = env.status === 'installing'
                ? '正在准备…'
                : (env.status === 'failed' || env.status === 'ready' ? '重新准备 Python' : '准备 Python 环境');
        }
        if (env.status === 'installing') {
            if (!musetalkPoll) {
                musetalkPoll = setInterval(() => {
                    loadMusetalk().catch((e) => setStatus(e.message, 'error'));
                }, 2000);
            }
        } else if (musetalkPoll) {
            clearInterval(musetalkPoll);
            musetalkPoll = null;
        }
    }

    async function prepareMusetalkPython() {
        setStatus('开始准备 MuseTalk 的 Python 环境…');
        await api('/api/models/lipsync/musetalk/python', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ root: $('musetalkRoot')?.value || '', python: '' }),
        });
        await loadMusetalk();
    }

    async function initMusetalk() {
        setStatus('正在检查 MuseTalk…');
        const data = await api('/api/models/lipsync/musetalk', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                root: $('musetalkRoot')?.value || '',
                python: $('musetalkPython')?.value || '',
            }),
        });
        setStatus('MuseTalk 已初始化', 'ok');
        await loadMusetalk();
        return data;
    }

    $('initMusetalkBtn')?.addEventListener('click', () => initMusetalk().catch((e) => setStatus(e.message, 'error')));
    $('prepareMusetalkPythonBtn')?.addEventListener('click', () => prepareMusetalkPython().catch((e) => setStatus(e.message, 'error')));

    let lipSyncPoll = null;

    function paintDownload(prefix, download) {
        const wrap = $(prefix + 'ProgressWrap');
        const downloading = download.status === 'downloading' || download.status === 'deploying';
        if (wrap) wrap.hidden = !downloading && !download.progress;
        const percent = Math.max(0, Math.min(100, Number(download.percent) || 0));
        const percentEl = $(prefix + 'Percent');
        const label = $(prefix + 'StepLabel');
        const fill = $(prefix + 'BarFill');
        if (percentEl) percentEl.textContent = `${percent}%`;
        if (label) label.textContent = download.error || download.progress || '';
        if (fill) fill.style.width = `${percent}%`;
        return downloading;
    }

    function renderLipSync(data) {
        const box = $('lipSyncEngines');
        if (!box) return;
        const engines = Array.isArray(data.engines) ? data.engines : [];
        box.innerHTML = engines.map((row) => {
            const mark = row.available ? '✓' : '✗';
            return `<p><strong>${mark} ${row.name || ''}</strong> ${row.reason || ''}<br><span>${row.note || ''}</span></p>`;
        }).join('') || '<p>没有读到口型引擎状态</p>';
        const echoBusy = paintDownload('echomimic', data.echomimic || {});
        const wavBusy = paintDownload('wav2lip', data.wav2lip || {});
        const echoCancel = $('cancelEchoMimicBtn');
        const wavCancel = $('cancelWav2LipBtn');
        const echoButton = $('downloadEchoMimicBtn');
        const wavButton = $('downloadWav2LipBtn');
        if (echoCancel) echoCancel.hidden = !echoBusy;
        if (wavCancel) wavCancel.hidden = !wavBusy;
        if (echoButton) echoButton.disabled = echoBusy;
        if (wavButton) wavButton.disabled = wavBusy;
        if ((echoBusy || wavBusy) && !lipSyncPoll) {
            lipSyncPoll = setInterval(() => loadLipSync().catch((e) => setStatus(e.message, 'error')), 2000);
        } else if (!echoBusy && !wavBusy && lipSyncPoll) {
            clearInterval(lipSyncPoll);
            lipSyncPoll = null;
        }
    }

    async function loadLipSync() {
        const data = await api('/api/models/lipsync');
        renderLipSync(data);
        return data;
    }

    $('downloadEchoMimicBtn')?.addEventListener('click', () => {
        setStatus('开始下载并部署 EchoMimic…');
        api('/api/models/lipsync/echomimic/download', { method: 'POST', body: '{}' })
            .then(renderLipSync)
            .catch((e) => setStatus(e.message, 'error'));
    });
    $('cancelEchoMimicBtn')?.addEventListener('click', () => {
        api('/api/models/lipsync/echomimic/cancel', { method: 'POST', body: '{}' })
            .then(renderLipSync)
            .catch((e) => setStatus(e.message, 'error'));
    });
    $('downloadWav2LipBtn')?.addEventListener('click', () => {
        setStatus('开始下载 Wav2Lip…');
        api('/api/models/lipsync/wav2lip/download', { method: 'POST', body: '{}' })
            .then(renderLipSync)
            .catch((e) => setStatus(e.message, 'error'));
    });
    $('cancelWav2LipBtn')?.addEventListener('click', () => {
        api('/api/models/lipsync/wav2lip/cancel', { method: 'POST', body: '{}' })
            .then(renderLipSync)
            .catch((e) => setStatus(e.message, 'error'));
    });

    loadConfig().catch((e) => setStatus(e.message, 'error'));
    loadFunAsrStatus().catch((e) => setStatus(e.message, 'error'));
    loadMusetalk().catch((e) => setStatus(e.message, 'error'));
    loadLipSync().catch((e) => setStatus(e.message, 'error'));
})();
