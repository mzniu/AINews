(function () {
    let scoringState = { dimensions: [], presets: [], weights: {}, grades: {} };
    let dirty = false;
    let scoringLoaded = false;
    let scoringLoadSeq = 0;

    const $ = (id) => document.getElementById(id);

    function setStatus(text, type = '') {
        const bar = $('scoringStatusBar');
        if (!bar) return;
        bar.textContent = text;
        bar.className = 'status-bar' + (type ? ` ${type}` : '');
    }

    function markDirty() {
        dirty = true;
        setStatus('有未保存的修改', '');
    }

    function pct(value) {
        return Math.round(Number(value) * 1000) / 10;
    }

    function updateWeightSum() {
        const weights = collectWeights();
        const sum = Object.values(weights).reduce((acc, v) => acc + v, 0);
        const el = $('scoringWeightSum');
        if (el) {
            el.textContent = `合计 ${pct(sum)}%`;
            el.className = 'badge' + (Math.abs(sum - 1) > 0.02 ? ' badge-warn' : '');
        }
    }

    function renderPresetOptions(data) {
        const select = $('scoringPresetSelect');
        if (!select) return;
        const options = (data.presets || []).map((preset) =>
            `<option value="${preset.id}">${escapeHtml(preset.label)}</option>`
        );
        options.push('<option value="custom">自定义权重</option>');
        select.innerHTML = options.join('');
        select.value = data.profile || 'flash_news';
        updatePresetDescription(data);
    }

    function updatePresetDescription(data) {
        const desc = $('scoringPresetDesc');
        const select = $('scoringPresetSelect');
        if (!desc || !select) return;
        if (select.value === 'custom') {
            desc.textContent = '当前为自定义权重，可拖动滑块微调各维度占比。';
            return;
        }
        const preset = (data.presets || []).find((item) => item.id === select.value);
        desc.textContent = preset ? preset.description : '';
    }

    function renderWeights(data) {
        const list = $('scoringWeightsList');
        if (!list) return;
        const dimensions = data.dimensions || [];
        list.innerHTML = dimensions.map((dim) => {
            const value = Number((data.weights || {})[dim.key] || 0);
            return `
                <div class="scoring-weight-row" data-key="${escapeAttr(dim.key)}">
                    <div class="scoring-weight-head">
                        <strong>${escapeHtml(dim.label)}</strong>
                        <span class="scoring-weight-pct" data-pct-for="${escapeAttr(dim.key)}">${pct(value)}%</span>
                    </div>
                    <input type="range" class="scoring-weight-slider" data-weight-key="${escapeAttr(dim.key)}"
                        min="0" max="40" step="1" value="${Math.round(value * 100)}">
                    <p class="hint">${escapeHtml(dim.hint || '')}</p>
                </div>
            `;
        }).join('');

        list.querySelectorAll('.scoring-weight-slider').forEach((slider) => {
            slider.addEventListener('input', () => {
                const key = slider.dataset.weightKey;
                const pctEl = list.querySelector(`[data-pct-for="${key}"]`);
                if (pctEl) pctEl.textContent = `${slider.value}%`;
                $('scoringPresetSelect').value = 'custom';
                updatePresetDescription({ presets: scoringState.presets });
                updateWeightSum();
                markDirty();
            });
        });
        updateWeightSum();
    }

    function renderAutoLlm(data) {
        const auto = data.auto_llm || {};
        const enabledEl = $('postScoreAutoLlmEnabled');
        const gradeEl = $('postScoreAutoLlmMinGrade');
        if (enabledEl) {
            enabledEl.value = String(auto.enabled !== false);
        }
        if (gradeEl && auto.min_grade) {
            gradeEl.value = auto.min_grade;
        }
        updateAutoLlmHint(auto);
    }

    function updateAutoLlmHint(auto) {
        const hint = $('postScoreAutoLlmHint');
        if (!hint) return;
        const mg = auto.media_pipeline_min_grade || 'S';
        const ms = auto.media_pipeline_min_score != null ? Math.round(Number(auto.media_pipeline_min_score)) : 80;
        hint.textContent =
            `自动出片门槛（爬取配置页）：等级 ${mg} 及以上或总分 ≥ ${ms}。` +
            ' 启用评阅时，规则分先过上述门槛且规则等级 ≥ 所选等级，才会调用 LLM；评阅后仍过出片门槛才入队出片。';
    }

    function renderGrades(data) {
        const grades = data.grades || {};
        $('gradeThresholdS').value = grades.S ?? 85;
        $('gradeThresholdA').value = grades.A ?? 70;
        $('gradeThresholdB').value = grades.B ?? 55;
        $('gradeThresholdC').value = grades.C ?? 40;
    }

    function collectWeights() {
        const weights = {};
        document.querySelectorAll('.scoring-weight-slider').forEach((slider) => {
            weights[slider.dataset.weightKey] = Number(slider.value) / 100;
        });
        return weights;
    }

    function collectGrades() {
        return {
            S: Number($('gradeThresholdS').value),
            A: Number($('gradeThresholdA').value),
            B: Number($('gradeThresholdB').value),
            C: Number($('gradeThresholdC').value),
        };
    }

    function applyPresetToForm(preset) {
        if (!preset) return;
        document.querySelectorAll('.scoring-weight-slider').forEach((slider) => {
            const key = slider.dataset.weightKey;
            const value = Number((preset.weights || {})[key] || 0);
            slider.value = Math.round(value * 100);
            const pctEl = document.querySelector(`[data-pct-for="${key}"]`);
            if (pctEl) pctEl.textContent = `${pct(value)}%`;
        });
        const grades = preset.grades || {};
        $('gradeThresholdS').value = grades.S ?? $('gradeThresholdS').value;
        $('gradeThresholdA').value = grades.A ?? $('gradeThresholdA').value;
        $('gradeThresholdB').value = grades.B ?? $('gradeThresholdB').value;
        $('gradeThresholdC').value = grades.C ?? $('gradeThresholdC').value;
        updateWeightSum();
    }

    function applyConfig(data) {
        scoringState = data;
        dirty = false;
        renderPresetOptions(data);
        renderWeights(data);
        renderGrades(data);
        renderAutoLlm(data);
    }

    async function loadScoringSettings(force = false) {
        if (dirty && !force) {
            setStatus('有未保存的修改（切换标签不会丢弃；点保存或重新加载）', '');
            return;
        }
        if (scoringLoaded && !force) {
            return;
        }
        const seq = ++scoringLoadSeq;
        setStatus('加载中…');
        const resp = await fetch('/api/ingestion/scoring/settings');
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
        if (seq !== scoringLoadSeq || (dirty && !force)) {
            return;
        }
        applyConfig(data);
        scoringLoaded = true;
        setStatus(data.has_local_override ? '已加载评分配置' : '使用默认评分模板（尚未保存本地覆盖）', 'ok');
    }

    async function saveScoringSettings(payload) {
        const resp = await fetch('/api/ingestion/scoring/settings', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || '保存失败');
        applyConfig(data);
        dirty = false;
        setStatus(data.message || '评分配置已保存', 'ok');
        return data;
    }

    function escapeHtml(s) {
        return String(s || '').replace(/[&<>"']/g, (c) => ({
            '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
        })[c]);
    }

    function escapeAttr(s) {
        return escapeHtml(s).replace(/"/g, '&quot;');
    }

    window.loadScoringSettings = loadScoringSettings;
    window.scoringSettingsDirty = () => dirty;

    $('scoringPresetSelect')?.addEventListener('change', (event) => {
        const presetId = event.target.value;
        updatePresetDescription(scoringState);
        if (presetId === 'custom') {
            markDirty();
            return;
        }
        const preset = (scoringState.presets || []).find((item) => item.id === presetId);
        applyPresetToForm(preset);
        markDirty();
    });

    ['gradeThresholdS', 'gradeThresholdA', 'gradeThresholdB', 'gradeThresholdC'].forEach((id) => {
        $(id)?.addEventListener('input', () => markDirty());
    });

    ['postScoreAutoLlmEnabled', 'postScoreAutoLlmMinGrade'].forEach((id) => {
        $(id)?.addEventListener('change', () => markDirty());
    });

    $('saveScoringBtn')?.addEventListener('click', () => {
        const preset = $('scoringPresetSelect').value;
        const payload = {
            grades: collectGrades(),
            auto_llm_enabled: $('postScoreAutoLlmEnabled')?.value === 'true',
            auto_llm_min_grade: $('postScoreAutoLlmMinGrade')?.value || 'A',
        };
        if (preset === 'custom') {
            payload.profile = 'custom';
            payload.weights = collectWeights();
        } else {
            payload.profile = preset;
        }
        saveScoringSettings(payload).catch((e) => setStatus(e.message, 'error'));
    });

    $('reloadScoringBtn')?.addEventListener('click', () => {
        if (dirty && !window.confirm('有未保存的修改，确定重新加载？')) return;
        scoringLoaded = false;
        loadScoringSettings(true).catch((e) => setStatus(e.message, 'error'));
    });
})();
