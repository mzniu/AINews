(function () {
    const $ = (id) => document.getElementById(id);

    function setStatus(text, type = '') {
        const bar = $('coverImageStatusBar');
        if (!bar) return;
        bar.textContent = text;
        bar.className = 'status-bar' + (type ? ` ${type}` : '');
    }

    async function api(path, options = {}) {
        const resp = await fetch(path, {
            ...options,
            headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
            const detail = data.detail || data.message || `HTTP ${resp.status}`;
            throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
        }
        return data;
    }

    function fillForm(data) {
        const vs = data.videostudio || {};
        if ($('coverImageProvider')) $('coverImageProvider').value = data.provider || 'auto';
        if ($('coverImageApiBase')) $('coverImageApiBase').value = vs.api_base || '';
        const ratio = vs.aspect_ratio || '9:16 (Vertical)';
        const aspectEl = $('coverImageAspect');
        if (aspectEl) {
            const known = [...aspectEl.options].some((o) => o.value === ratio);
            if (!known && ratio) {
                const opt = document.createElement('option');
                opt.value = ratio;
                opt.textContent = ratio;
                aspectEl.appendChild(opt);
            }
            aspectEl.value = ratio;
        }
        const mp = vs.megapixels ?? 1.5;
        const mpEl = $('coverImageMegapixels');
        if (mpEl) {
            const mpStr = String(mp);
            if (![...mpEl.options].some((o) => o.value === mpStr)) {
                const opt = document.createElement('option');
                opt.value = mpStr;
                opt.textContent = `${mpStr} MP`;
                mpEl.appendChild(opt);
            }
            mpEl.value = mpStr;
        }
        if ($('coverImageTimeout')) $('coverImageTimeout').value = vs.job_timeout_sec ?? 180;
        const hint = $('coverImageApiKeyHint');
        if (hint) {
            hint.textContent = data.has_api_key
                ? `已保存密钥：${data.api_key_masked || '（已配置）'}`
                : '尚未保存 API Key';
        }
        const eff = $('coverImageEffectiveProvider');
        if (eff) {
            const ep = data.effective_provider || '（未就绪）';
            eff.textContent = `当前可用引擎：${ep}${data.seedance_configured ? '；检测到火山 Ark 环境变量' : ''}`;
        }
    }

    function collectPayload() {
        return {
            provider: $('coverImageProvider')?.value || 'auto',
            api_key: ($('coverImageApiKey')?.value || '').trim(),
            videostudio: {
                api_base: ($('coverImageApiBase')?.value || '').trim(),
                aspect_ratio: ($('coverImageAspect')?.value || '9:16 (Vertical)').trim(),
                megapixels: Number($('coverImageMegapixels')?.value || 1.5),
                job_timeout_sec: Number($('coverImageTimeout')?.value || 180),
            },
        };
    }

    async function loadCoverImageSettings() {
        const data = await api('/api/cover-image/settings');
        fillForm(data);
        setStatus(data.has_local_file ? '已加载本地配置' : '使用仓库默认模板', 'ok');
    }

    async function saveCoverImageSettings() {
        const data = await api('/api/cover-image/settings', {
            method: 'PUT',
            body: JSON.stringify(collectPayload()),
        });
        fillForm(data);
        if ($('coverImageApiKey')) $('coverImageApiKey').value = '';
        setStatus(data.message || '已保存', 'ok');
    }

    async function testCoverImageSettings() {
        setStatus('正在测试连接…');
        const data = await api('/api/cover-image/settings/test', { method: 'POST', body: '{}' });
        setStatus(data.message || '连接成功', 'ok');
    }

    $('saveCoverImageBtn')?.addEventListener('click', () => {
        saveCoverImageSettings().catch((e) => setStatus(e.message, 'error'));
    });
    $('testCoverImageBtn')?.addEventListener('click', () => {
        testCoverImageSettings().catch((e) => setStatus(e.message, 'error'));
    });

    window.loadCoverImageSettings = loadCoverImageSettings;
})();