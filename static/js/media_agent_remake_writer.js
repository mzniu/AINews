/* The writer only produces a local diff. The versioned editor owns persistence. */
window.openRemakeWriter = async function ({modal, api, send, endpoint, edit, part, esc, options, personal, apply}) {
    const catalog = await api(endpoint + '/remake/writing');
    const dialog = document.createElement('dialog');
    dialog.id = 'rm-writer';
    dialog.className = 'rm-dialog';
    dialog.setAttribute('aria-label', '按我的风格改稿');
    modal.append(dialog);
    const $ = selector => dialog.querySelector(selector);
    const index = id => edit.lines.findIndex(line => line.id === id);
    const layouts = {full:'全屏主播', left:'左小窗', right:'右小窗', hidden:'仅旁白'};
    const style = edit.writing;
    const visuals = new Map();
    let request, changes, working = false;
    dialog.innerHTML = `<div class="rm-row"><h2>按我的风格改稿</h2>
        <button type="button" id="rw-close">返回分镜</button></div>
        <p role="status" class="rm-warning" id="rw-status" hidden></p>
        <div id="rw-form" class="rm-stack">
            ${personal ? `<b>个人风格 · ${esc(personal.name)} · 第 ${personal.revision} 版</b>` : ''}
            <div class="rm-row">
                <label>范围<select id="rw-part"><option value="">整片</option>
                    <option value="${esc(edit.lines[part].id)}">只改第 ${part+1} 段</option></select></label>
                <label>口播打法<select id="rw-book"><option value="">不使用</option>${options(catalog.playbooks, style.playbook_id)}</select></label>
                <label>长期偏好<select id="rw-preference"><option value="">不使用</option>${options(catalog.preferences, style.preference)}</select></label>
            </div>
            <label class="rm-col">本片要求<textarea id="rw-instruction" rows="2" maxlength="1500"
                placeholder="例如，开头改成提问，操作时隐藏主播，补一个有依据的案例。">${esc(style.instruction || '按原片结构，用我的资料写成简短、自然的口播。')}</textarea></label>
            <label class="rm-col">自己的资料或按段写好的讲稿<textarea id="rw-facts" rows="5" maxlength="8000"
                placeholder="粘贴事实、实测记录、案例或讲稿。只参考结构时，原片逐字稿不会作为资料。"></textarea></label>
            <div class="rm-row"><input type="search" id="rw-query" placeholder="输入标题关键词" aria-label="资讯标题">
                <button id="rw-search">从资讯库选择</button></div>
            <select id="rw-article" aria-label="选择资讯" hidden></select>
            <details id="rw-visuals"><summary>按现有素材改稿 · 已选 <span id="rw-count">0</span> 份</summary>
                <div class="rm-stack">
                    <small>可勾选最多 6 份。只提供画面描述，不作为事实或引文，也不会自动替换镜头。</small>
                    <div class="rm-row"><input id="rw-keyword" type="search" maxlength="300" aria-label="素材关键词" placeholder="产品、动作或版本">
                    <button id="rw-lookup">查找可用画面</button></div>
                    <div id="rw-options" class="rm-stack"></div>
                </div>
            </details>
            <small>语言模型仅在你核对并确认后收到本次文字。采用建议后仍需保存草稿。</small>
            <div class="rm-row"><button class="rm-primary" id="rw-check">核对发送内容</button>
                <button id="rw-local">按行填入 · 仅本机</button></div>
        </div>
        <div id="rw-checklist" class="rm-stack" hidden></div>
        <div id="rw-changes" class="rm-stack" hidden></div>`;
    const note = text => {
        $('#rw-status').textContent = text;
        $('#rw-status').hidden = !text;
    };
    function step(name) {
        for (const id of ['form','checklist','changes']) $('#rw-' + id).hidden = name !== id;
        dialog.scrollTop = 0;
    }
    async function run(fn, label) {
        if (working) return;
        working = true;
        note(label);
        dialog.querySelectorAll('button').forEach(el => el.disabled = true);
        try { await fn(); note(''); }
        catch (e) { note(e.message); }
        finally {
            working = false;
            dialog.querySelectorAll('button').forEach(el => el.disabled = false);
        }
    }
    function review(result) {
        changes = result.changes;
        $('#rw-changes').innerHTML = `<h3>建议改动 · ${changes.length} 项</h3>
            <small>可取消勾选。时长按字数估算，以实际配音为准。请确认事实、实测和引用。</small>
            ${changes.map((row,i) => {
                const n = index(row.id);
                const layout = row.presenter && layouts[row.presenter];
                const reset = !row.add_after && row.presenter === 'full' && edit.lines[n].shots[0].kind !== 'base';
                return `<article class="rm-stack"><label>
                    <input type="checkbox" data-change="${i}" ${row.warnings.length || reset ? '' : 'checked'}>
                    <b>第 ${n + 1} 段${row.add_after ? '后扩充' : ' · ' + esc(edit.lines[n].role)}</b>
                    <small>${row.duration_delta >= 0 ? '+' : ''}${row.duration_delta} 秒</small></label>
                    ${row.previous ? `<small>原稿　${esc(row.previous)}</small>` : ''}
                    <p>${esc(row.text)}</p>
                    ${row.source_note ? `<small>依据　${esc(row.source_note)}</small>` : ''}
                    ${layout ? `<small>首镜　${layout}</small>` : ''}
                    ${reset ? '<p class="rm-warning">改为全屏主播会替换首镜已选画面，请确认。</p>' : ''}
                    ${row.need ? `<small>画面建议　${esc(row.need)}</small>` : ''}
                    ${row.warnings.map(w => `<p class="rm-warning">${esc(w)}</p>`).join('')}</article>`;
            }).join('')}
            ${result.skipped.map(s => `<small>${esc(s)}</small>`).join('')}
            <div class="rm-row"><button data-back>返回调整</button>
            ${changes.length ? '<button id="rw-apply" class="rm-primary">应用所选修改</button>' : '<small>没有可用的改稿建议，草稿保持不变。</small>'}</div>`;
        step('changes');
    }
    function localDraft() {
        const rows = $('#rw-facts').value.split(/\r?\n/).map(t => t.trim()).filter(Boolean);
        const target = edit.lines.filter(l => (!$('#rw-part').value || l.id === $('#rw-part').value) && !l.locks.includes('text'));
        if (!target.length) return note('所选段落的文案已锁定，请先解锁或切换范围。');
        if (!rows.length || rows.length > target.length || rows.some(t => t.length > 2000)) {
            return note(`请填写 1–${target.length} 行，每行最多 2000 字。锁定文案的段落会跳过。`);
        }
        request = null;
        review({changes: rows.map((text, i) => ({id:target[i].id, previous:target[i].text, text,
            source_note:target[i].source_note, duration_delta:Number(((text.length-target[i].text.length)/4.5).toFixed(1)),
            warnings:[]})), skipped:[]});
    }
    const describe = row => [row.name, row.product_version, row.tags,
        row.kind === 'image' ? '图片' : `视频 ${row.duration_sec} 秒`].filter(Boolean).join(' · ');
    async function lookup() {
        const result = await send(endpoint + '/remake/library/search', {query:$('#rw-keyword').value, browse:true});
        const rows = new Map(visuals);
        for (const row of result.items) rows.set(row.id, row);
        $('#rw-options').innerHTML = Array.from(rows.values()).map(row =>
            `<label><input type="checkbox" value="${esc(row.id)}" ${visuals.has(row.id) ? 'checked' : ''}>${esc(describe(row))}</label>`).join('') +
            (!result.items.length ? '<small>没有新匹配，试试其他关键词。</small>' :
                result.total > result.items.length ? '<small>仅展示前 12 份，可细化关键词。</small>' : '');
        $('#rw-options').onchange = event => {
            const box = event.target;
            if (box.checked && visuals.size >= 6) {
                box.checked = false;
                return note('每次最多选 6 份素材');
            }
            note('');
            if (box.checked) visuals.set(box.value, rows.get(box.value));
            else visuals.delete(box.value);
            $('#rw-count').textContent = visuals.size;
        };
    }
    async function check() {
        request = {version:edit.version, part_id:$('#rw-part').value, instruction:$('#rw-instruction').value.trim(),
            facts:$('#rw-facts').value, article_id:$('#rw-article').value, playbook_id:$('#rw-book').value,
            preference:$('#rw-preference').value, style_id:style.style_id || '', visual_ids:[...visuals.keys()]};
        const result = await send(endpoint + '/remake/brief', request);
        request.consent = result.consent;
        const p = result.payload;
        $('#rw-checklist').innerHTML = `<b>请核对将发给当前语言模型的文字</b>
            <small>仅发送下列要求、所选文字、分段编号、锁定项、画面类型和时长。不会上传原片、原声、形象或本地文件。</small>
            <article>${esc(p.instruction)} · 目标 ${p.target_sec} 秒</article>
            ${p.personal_style ? `<article><b>个人风格</b><p>${esc(p.personal_style.voice)}</p><small>避免表达　${esc(p.personal_style.avoid || '未设置')}</small></article>` : ''}
            ${p.visuals ? `<article><b>可用画面描述 · 仅用于选镜</b>${p.visuals.map(row => `<p>${esc(describe(row))}</p>`).join('')}</article>` : ''}
            ${Object.entries({...p.sources, '口播打法':p.playbook, '长期偏好':p.preference}).filter(([,v]) => v).map(([k,v]) =>
                `<article><b>${esc(k)}</b><p>${esc(v)}</p></article>`).join('')}
            ${p.lines.map(l => `<article><b>${esc(l.role)} · ${l.original_sec} 秒</b><p>${esc(l.text)}</p><small>${esc(l.source_note)}</small></article>`).join('')}
            <div class="rm-row"><button data-back>返回调整</button>
            <button class="rm-primary" id="rw-send">确认发送并生成建议</button></div>`;
        step('checklist');
    }
    dialog.addEventListener('click', event => {
        event.stopPropagation();
        const button = event.target.closest('button');
        if (!button || working) return;
        if (button.hasAttribute('data-back')) { note(''); step('form'); return; }
        switch (button.id) {
            case 'rw-close': dialog.close(); break;
            case 'rw-lookup': return run(lookup, '查找已入库素材…');
            case 'rw-search': return run(async () => {
                const result = await api('/api/media-agent/articles?q=' + encodeURIComponent($('#rw-query').value.trim()));
                const el = $('#rw-article');
                el.hidden = false;
                el.innerHTML = `<option value="">${result.articles.length ? '请选择资讯' : '没有匹配的资讯'}</option>` +
                    options(Object.fromEntries(result.articles.map(a => [a.id,a.title])));
            }, '检索资讯库…');
            case 'rw-check': return run(check, '整理本次资料…');
            case 'rw-local': note(''); return localDraft();
            case 'rw-send': return run(async () => {
                const result = await send(endpoint + '/remake/suggest', request);
                if (result.version !== edit.version) throw new Error('作品已变化，请重新核对');
                review(result);
            }, '正在生成建议，草稿还没有变化…');
            case 'rw-apply': {
                const selected = [...dialog.querySelectorAll('[data-change]:checked')].map(el => changes[Number(el.dataset.change)]);
                if (!selected.length) return note('请勾选要应用的修改');
                const writing = request && {instruction:request.instruction, playbook_id:request.playbook_id,
                    preference:request.preference, style_id:request.style_id};
                dialog.close();
                apply(selected, writing);
            }
        }
    });
    dialog.oncancel = event => {
        event.stopPropagation();
        if (working) event.preventDefault();
    };
    dialog.onclose = () => dialog.remove();
    dialog.showModal();
};
