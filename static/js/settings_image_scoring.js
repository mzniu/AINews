(function () {
    let scoringState = { dimensions: [], presets: [], weights: {}, grades: {} };
    let dirty = false;

    const $ = (id) => document.getElementById(id);

    function setStatus(text, type = '') {
        const bar = $('imageScoringStatusBar');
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
        const el = $('imageScoringWeightSum');
        if (el) {
            el.textContent = `合计 ${pct(sum)}%`;
            el.className = 'badge' + (Math.abs(sum - 1) > 0.02 ? ' badge-warn' : '');
        }
    }

    function renderPresetOptions(data) {
        const select = $('imageScoringPresetSelect');
        if (!select) return;
        const options = (data.presets || []).map((preset) =>
            `<option value="${preset.id}">${escapeHtml(preset.label)}</option>`
        );
        options.push('<option value="custom">自定义权重</option>');
        select.innerHTML = options.join('');
        select.value = data.profile || 'short_video_clip';
        updatePresetDescription(data);
    }

    function updatePresetDescription(data) {
        const desc = $('imageScoringPresetDesc');
        const select = $('imageScoringPresetSelect');
        if (!desc || !select) return;
        if (select.value === 'custom') {
            desc.textContent = '当前为自定义权重，可拖动滑块微调各维度占比。';
            return;
        }
        const preset = (data.presets || []).find((item) => item.id === select.value);
        desc.textContent = preset ? preset.description : '';
    }

    function renderWeights(data) {
        const list = $('imageScoringWeightsList');
        if (!list) return;
        const note = data.spread_note
            ? `<p class="hint">${escapeHtml(data.spread_note)}</p>`
            : '';
        const dimensions = (data.editorial_dimensions || data.dimensions || []).filter((dim) => !dim.retired);
        list.innerHTML = note + dimensions.map((dim) => {
            const value = Number((data.weights || {})[dim.key] || 0);
            return `
                <div class="scoring-weight-row" data-key="${escapeAttr(dim.key)}">
                    <div class="scoring-weight-head">
                        <strong>${escapeHtml(dim.label)}</strong>
                        <span class="scoring-weight-pct" data-pct-for="${escapeAttr(dim.key)}">${pct(value)}%</span>
                    </div>
                    <input type="range" class="scoring-weight-slider image-scoring-weight-slider" data-weight-key="${escapeAttr(dim.key)}"
                        min="0" max="50" step="1" value="${Math.round(value * 100)}">
                    <p class="hint">${escapeHtml(dim.hint || '')}</p>
                </div>
            `;
        }).join('');

        list.querySelectorAll('.image-scoring-weight-slider').forEach((slider) => {
            slider.addEventListener('input', () => {
                const key = slider.dataset.weightKey;
                const pctEl = list.querySelector(`[data-pct-for="${key}"]`);
                if (pctEl) pctEl.textContent = `${slider.value}%`;
                $('imageScoringPresetSelect').value = 'custom';
                updatePresetDescription({ presets: scoringState.presets });
                updateWeightSum();
                markDirty();
            });
        });
        updateWeightSum();
    }

    function renderGrades(data) {
        const grades = data.grades || {};
        $('imageGradeThresholdA').value = grades.A ?? 80;
        $('imageGradeThresholdB').value = grades.B ?? 60;
        $('imageGradeThresholdC').value = grades.C ?? 40;
    }

    function renderVideoSelection(data) {
        const vs = data.video_selection || {};
        const box = $('videoIncludeAssetLibrary');
        if (box) box.checked = (vs.include_asset_library ?? data.video_include_asset_library) !== false;
        const sortMode = $('videoLibrarySortMode');
        if (sortMode) sortMode.value = vs.library_sort_mode || 'relevance_first';
        const minScore = $('videoLibraryMinScore');
        if (minScore) {
            minScore.value = vs.library_min_relevance_score ?? vs.library_min_score ?? 60;
        }
        const minCos = $('videoLibraryMinCosine');
        const effective =
            vs.library_min_cosine_effective ??
            vs.library_min_cosine ??
            data.image_search_min_cosine ??
            0.58;
        if (minCos) {
            minCos.value = String(effective);
        }
        const cosHint = $('videoLibraryMinCosineHint');
        if (cosHint) {
            const local = data.image_search_min_cosine_local
                || (vs.library_min_cosine != null && vs.library_min_cosine !== '');
            cosHint.textContent = local
                ? `当前生效值 ${effective}（已保存本地覆盖）。越高越严，过低易退回关键词搜库。`
                : `当前生效值 ${effective}（来自默认配置）。保存后将写入本地覆盖。`;
        }
        const cooldown = $('videoLibraryCooldownDays');
        if (cooldown) cooldown.value = vs.library_usage_cooldown_days ?? 7;
        const maxPer = $('videoLibraryMaxPerArticle');
        if (maxPer) maxPer.value = vs.library_max_per_source_article ?? 2;
        const mmr = $('videoLibraryMmrEnabled');
        if (mmr) mmr.checked = vs.library_mmr_enabled !== false;
        const hard = $('videoLibraryUsageHardExclude');
        if (hard) hard.checked = !!vs.library_usage_hard_exclude;
    }

    function collectVideoSelection() {
        const minCosRaw = ($('videoLibraryMinCosine')?.value || '').trim();
        let libraryMinCosine = Number(minCosRaw);
        if (!Number.isFinite(libraryMinCosine) || libraryMinCosine <= 0 || libraryMinCosine > 1) {
            throw new Error('素材库向量最低相似度须在 0.01–1 之间');
        }
        const payload = {
            include_asset_library: !!$('videoIncludeAssetLibrary')?.checked,
            library_sort_mode: $('videoLibrarySortMode')?.value || 'relevance_first',
            library_min_relevance_score: Number($('videoLibraryMinScore')?.value || 60),
            library_min_cosine: libraryMinCosine,
            library_mmr_enabled: !!$('videoLibraryMmrEnabled')?.checked,
            library_usage_cooldown_days: Number($('videoLibraryCooldownDays')?.value || 0),
            library_usage_hard_exclude: !!$('videoLibraryUsageHardExclude')?.checked,
            library_max_per_source_article: Number($('videoLibraryMaxPerArticle')?.value || 2),
        };
        return payload;
    }

    function renderGifBoost(data) {
        const box = $('imagePreferGifBoost');
        if (box) box.checked = !!data.prefer_gif_boost;
        const boostHint = $('imageGifBoostHint');
        if (boostHint) boostHint.textContent = String(Math.round(Number(data.gif_boost_points) || 25));
        const animHint = $('imageAnimatedBonusHint');
        if (animHint) animHint.textContent = String(Math.round(Number(data.animated_bonus) || 8));
    }

    function collectWeights() {
        const weights = {};
        document.querySelectorAll('.image-scoring-weight-slider').forEach((slider) => {
            weights[slider.dataset.weightKey] = Number(slider.value) / 100;
        });
        return weights;
    }

    function collectGrades() {
        return {
            A: Number($('imageGradeThresholdA').value),
            B: Number($('imageGradeThresholdB').value),
            C: Number($('imageGradeThresholdC').value),
        };
    }

    function applyPresetToForm(preset) {
        if (!preset) return;
        document.querySelectorAll('.image-scoring-weight-slider').forEach((slider) => {
            const key = slider.dataset.weightKey;
            const value = Number((preset.editorial_weights || preset.weights || {})[key] || 0);
            slider.value = Math.round(value * 100);
            const pctEl = document.querySelector(`[data-pct-for="${key}"]`);
            if (pctEl) pctEl.textContent = `${pct(value)}%`;
        });
        const grades = preset.grades || {};
        $('imageGradeThresholdA').value = grades.A ?? $('imageGradeThresholdA').value;
        $('imageGradeThresholdB').value = grades.B ?? $('imageGradeThresholdB').value;
        $('imageGradeThresholdC').value = grades.C ?? $('imageGradeThresholdC').value;
        updateWeightSum();
    }

    function applyConfig(data) {
        scoringState = data;
        dirty = false;
        renderPresetOptions(data);
        renderWeights(data);
        renderGrades(data);
        renderVideoSelection(data);
        renderGifBoost(data);
    }

    async function loadImageScoringSettings() {
        setStatus('加载中…');
        const resp = await fetch('/api/ingestion/image-scoring/settings');
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
        applyConfig(data);
        setStatus(
            data.has_local_override ? '已加载配图评分配置' : '使用默认配图评分模板（尚未保存本地覆盖）',
            'ok'
        );
    }

    async function saveImageScoringSettings(payload) {
        const resp = await fetch('/api/ingestion/image-scoring/settings', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || '保存失败');
        applyConfig(data);
        dirty = false;
        setStatus(data.message || '配图评分配置已保存', 'ok');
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

    window.loadImageScoringSettings = loadImageScoringSettings;

    $('imageScoringPresetSelect')?.addEventListener('change', (event) => {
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

    ['imageGradeThresholdA', 'imageGradeThresholdB', 'imageGradeThresholdC'].forEach((id) => {
        $(id)?.addEventListener('input', () => markDirty());
    });

    $('imagePreferGifBoost')?.addEventListener('change', () => markDirty());
    [
        'videoIncludeAssetLibrary',
        'videoLibrarySortMode',
        'videoLibraryMinScore',
        'videoLibraryMinCosine',
        'videoLibraryCooldownDays',
        'videoLibraryMaxPerArticle',
        'videoLibraryMmrEnabled',
        'videoLibraryUsageHardExclude',
    ].forEach((id) => {
        const el = $(id);
        if (!el) return;
        el.addEventListener('change', () => markDirty());
        el.addEventListener('input', () => markDirty());
    });

    $('saveImageScoringBtn')?.addEventListener('click', () => {
        const preset = $('imageScoringPresetSelect').value;
        let videoSel;
        try {
            videoSel = collectVideoSelection();
        } catch (err) {
            setStatus(err.message || String(err), 'error');
            return;
        }
        const payload = {
            grades: collectGrades(),
            prefer_gif_boost: !!$('imagePreferGifBoost')?.checked,
            video_include_asset_library: videoSel.include_asset_library,
            video_selection: videoSel,
        };
        if (preset === 'custom') {
            payload.profile = 'custom';
            payload.editorial_weights = collectWeights();
            payload.weights = collectWeights();
        } else {
            payload.profile = preset;
        }
        saveImageScoringSettings(payload).catch((e) => setStatus(e.message, 'error'));
    });

    $('reloadImageScoringBtn')?.addEventListener('click', () => {
        if (dirty && !window.confirm('有未保存的修改，确定重新加载？')) return;
        loadImageScoringSettings().catch((e) => setStatus(e.message, 'error'));
    });
})();
