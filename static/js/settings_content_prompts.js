(function () {
    const SECTIONS = [
        {
            title: '角色与宪法',
            desc: '系统角色与字段长度/格式约束。网友锐评、副标题句式等已移至默认打法（config/default_copy_playbook.yaml）或打法学习。',
            fields: [
                { key: 'system_role', label: '系统角色', rows: 6, large: true },
                { key: 'methodology_core', label: '方法论核心', rows: 8, large: true },
                { key: 'content_formula', label: '创作公式', rows: 8, large: true },
                { key: 'six_techniques_note', label: '六大标题技法', rows: 5 },
            ],
        },
        {
            title: '阶段 1 定位',
            desc: '先推断受众、钩子和夸赞标签，再生成各字段。',
            fields: [
                { key: 'stage1_infer', label: '阶段 1 推断', rows: 8, large: true },
                { key: 'praise_tag_candidates', label: '夸赞标签词库', rows: 7 },
            ],
        },
        {
            title: '主标题',
            desc: '抖音主标题第一行（main_line1）。',
            fields: [
                { key: 'main_line1_patterns', label: '主标题风格与禁令', rows: 12, large: true },
                { key: 'stage2_main_line1', label: '主标题字段规则', rows: 5 },
                { key: 'json_main_line1_hint', label: 'JSON 字段说明', input: true },
            ],
        },
        {
            title: '视频号短标题',
            desc: '微信视频号投稿标题（short_title）。',
            fields: [
                { key: 'short_title_patterns', label: '短标题风格', rows: 7 },
                { key: 'stage2_short_title', label: '短标题字段规则', rows: 4 },
                { key: 'json_short_title_hint', label: 'JSON 字段说明', input: true },
            ],
        },
        {
            title: '网友锐评',
            desc: '主标题第二行（main_line2），无争议钩子时应留空。',
            fields: [
                { key: 'netizen_comment_examples', label: '写作示例', rows: 10, large: true },
                { key: 'main_line2_patterns', label: '句式库', rows: 10, large: true },
                { key: 'json_main_line2_hint', label: 'JSON 字段说明', input: true },
            ],
        },
        {
            title: '副标题与流量钩子',
            desc: '副标题第一行轻观点，第二行流量钩子。',
            fields: [
                { key: 'subtitle_patterns', label: '副标题句式库', rows: 12, large: true },
                { key: 'traffic_hook_patterns', label: '流量钩子句式库', rows: 12, large: true },
                { key: 'json_sub_title_hint', label: '副标题 JSON 说明', input: true },
                { key: 'json_sub_title2_hint', label: '流量钩子 JSON 说明', input: true },
            ],
        },
        {
            title: '摘要',
            desc: '画面摘要，与口播稿区分。',
            fields: [
                { key: 'summary_patterns', label: '摘要写法', rows: 8, large: true },
                { key: 'stage2_summary', label: '摘要字段规则', rows: 4 },
                { key: 'json_summary_hint', label: 'JSON 字段说明', input: true },
            ],
        },
        {
            title: '阶段 2 结构、口播与标签',
            desc: '阶段 2 头/中/后段。口播字数请保留 {vmin} 与 {vmax}。',
            fields: [
                { key: 'stage2_head', label: '阶段 2 开头', rows: 4 },
                { key: 'stage2_mid', label: '网友锐评 / 副标题字段规则', rows: 8, large: true },
                { key: 'stage2_after_summary', label: '口播、标签与高亮', rows: 10, large: true },
                { key: 'json_voiceover_hint', label: '口播 JSON 说明', input: true },
            ],
        },
        {
            title: '评论区',
            desc: '发布后的首评，以及观众留言回复。',
            fields: [
                { key: 'first_comment_patterns', label: '首评', rows: 6 },
                { key: 'json_first_comment_hint', label: '首评 JSON 说明', input: true },
                { key: 'comment_reply_patterns', label: '观众评论回复', rows: 10, large: true },
            ],
        },
    ];

    const $ = (id) => document.getElementById(id);

    function fieldId(key) {
        return `titlePrompt__${key}`;
    }

    function escapeHtml(value) {
        return String(value ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function renderSections() {
        const root = $('titlePromptsSections');
        if (!root || root.dataset.rendered === '1') return;
        root.innerHTML = SECTIONS.map((section) => {
            const fields = section.fields
                .map((field) => {
                    const id = fieldId(field.key);
                    const hint = `<span class="title-prompt-key">${escapeHtml(field.key)}</span>`;
                    if (field.input) {
                        return `<div class="mt-3">
                    <label class="field-label" for="${id}">${escapeHtml(field.label)} ${hint}</label>
                    <input id="${id}" class="form-control" type="text">
                </div>`;
                    }
                    const large = field.large ? ' prompt-textarea-lg' : '';
                    return `<div class="mt-3">
                    <label class="field-label" for="${id}">${escapeHtml(field.label)} ${hint}</label>
                    <textarea id="${id}" class="form-control prompt-textarea${large}" rows="${field.rows || 6}"></textarea>
                </div>`;
                })
                .join('');
            return `<div class="card title-prompt-group">
                <h2>${escapeHtml(section.title)}</h2>
                <p class="section-desc">${escapeHtml(section.desc)}</p>
                ${fields}
            </div>`;
        }).join('');
        root.dataset.rendered = '1';
    }

    function setStatus(text, type = '') {
        const bar = $('titlePromptsStatusBar');
        if (!bar) return;
        bar.textContent = text;
        bar.className = 'status-bar' + (type ? ` ${type}` : '');
    }

    function fillForm(data) {
        SECTIONS.forEach((section) => {
            section.fields.forEach((field) => {
                const el = $(fieldId(field.key));
                if (el) el.value = data[field.key] || '';
            });
        });
    }

    function collectPayload() {
        const payload = {};
        SECTIONS.forEach((section) => {
            section.fields.forEach((field) => {
                const el = $(fieldId(field.key));
                if (!el) return;
                payload[field.key] = (el.value || '').trim();
            });
        });
        return payload;
    }

    async function loadPreview() {
        const preview = $('titlePromptsPreview');
        if (!preview) return;
        const resp = await fetch('/api/content-prompts/preview');
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
        preview.textContent = data.prompt || '';
    }

    async function loadTitlePromptSettings() {
        renderSections();
        setStatus('加载中…');
        const resp = await fetch('/api/content-prompts');
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || `HTTP ${resp.status}`);
        fillForm(data);
        if (data.stale_local_title_override) {
            setStatus(
                `已加载安装包内宪法 v${data.prompt_bundle_version || ''}（检测到旧版本地覆盖已自动忽略，可点「恢复默认」清理磁盘上的旧文件）`,
                'ok'
            );
        } else {
            setStatus(data.has_local_override ? '已加载（含本地覆盖）' : '已加载默认提示词', 'ok');
        }
        try {
            await loadPreview();
        } catch (err) {
            const preview = $('titlePromptsPreview');
            if (preview) preview.textContent = err.message || String(err);
        }
        return data;
    }

    async function saveTitlePromptSettings() {
        setStatus('保存中…');
        const resp = await fetch('/api/content-prompts', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(collectPayload()),
        });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || '保存失败');
        fillForm(data);
        setStatus(data.message || '标题与摘要提示词已保存', 'ok');
        await loadPreview();
    }

    async function resetTitlePromptSettings() {
        if (!window.confirm('恢复默认标题与摘要提示词？本地覆盖会被清除。')) return;
        setStatus('恢复中…');
        const resp = await fetch('/api/content-prompts/reset', { method: 'POST' });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || data.message || '恢复失败');
        fillForm(data);
        setStatus(data.message || '已恢复默认', 'ok');
        await loadPreview();
    }

    window.loadTitlePromptSettings = loadTitlePromptSettings;

    $('saveTitlePromptsBtn')?.addEventListener('click', () => {
        saveTitlePromptSettings().catch((err) => setStatus(err.message || String(err), 'error'));
    });
    $('reloadTitlePromptsBtn')?.addEventListener('click', () => {
        loadTitlePromptSettings().catch((err) => setStatus(err.message || String(err), 'error'));
    });
    $('resetTitlePromptsBtn')?.addEventListener('click', () => {
        resetTitlePromptSettings().catch((err) => setStatus(err.message || String(err), 'error'));
    });
    $('refreshTitlePromptsPreviewBtn')?.addEventListener('click', () => {
        loadPreview().catch((err) => {
            const preview = $('titlePromptsPreview');
            if (preview) preview.textContent = err.message || String(err);
            setStatus(err.message || String(err), 'error');
        });
    });
})();
