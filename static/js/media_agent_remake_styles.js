/* Saved rules are independent from this video's editable script and visual choices. */
window.openRemakeStyles = async function ({modal, api, send, endpoint, current, edit, esc, options, apply}) {
    const url = endpoint + '/remake/styles';
    const {accounts} = await api(endpoint + '/remake/accounts');
    const account = accounts.some(a => a.id === current?.account_id) ? current.account_id : '';
    const dialog = document.createElement('dialog');
    dialog.className = 'rm-dialog';
    dialog.id = 'rm-styles';
    dialog.setAttribute('aria-label', '个人风格');
    modal.append(dialog);
    const $ = selector => dialog.querySelector(selector);
    const video = {
        preset:{classic:'经典',signal:'蓝调科技',paper:'浅色专栏',ember:'暖色聚焦'},
        caption:{standard:'标准',large:'大字幕'}, transition:{cut:'直接切换',soft:'柔和入场'}
    };
    let versions = [], busy = false;
    const selected = () => versions.find(s => s.id === $('#rs-version').value);
    const styleValues = () => Object.fromEntries(Object.keys(video).map(k => [k, $('#rs-' + k).value]));
    dialog.innerHTML = `<div class="rm-row"><h2>个人风格</h2><button id="rs-close">返回分镜</button></div>
        <div id="rs-body" class="rm-stack">
            <small>风格只记录表达习惯和画面设置。账号用于分组，应用后不会改变发布账号、当前文案或镜头。</small>
            <div class="rm-row">
                <label>归属<select id="rs-account"><option value="">本机 · 不绑定账号</option>
                    ${options(Object.fromEntries(accounts.map(a => [a.id, a.name])), account)}</select></label>
                <label>风格版本<select id="rs-version"></select></label>
            </div>
            <details id="rs-samples" hidden><summary>从历史作品提炼</summary>
                <div class="rm-stack"><small>选 3 至 5 条本账号已发布的作品。只统计习惯，不复制讲稿和素材。</small>
                <div id="rs-list" class="rm-stack"></div>
                <button id="rs-analyze">提炼所选作品</button></div>
            </details>
            <label class="rm-col">风格名称<input id="rs-name" maxlength="60" placeholder="例如，操作教学"></label>
            <label class="rm-col">口播习惯<textarea id="rs-voice" maxlength="1200" rows="3"
                placeholder="例如，开头用一句提问，逐步讲清动作，结尾给一句建议。"></textarea></label>
            <label class="rm-col">避免的表达<input id="rs-avoid" maxlength="400" placeholder="例如，空泛的最高级"></label>
            <div class="rm-row">${Object.entries({preset:'配色',caption:'字幕',transition:'转场'}).map(([k,label]) =>
                `<label>${label}<select id="rs-${k}">${options(video[k])}</select></label>`).join('')}</div>
            <div class="rm-row">
                <button id="rs-create">保存新风格</button><button id="rs-revise">保存为下一版</button>
                <button id="rs-apply" class="rm-primary">应用到本片</button>
                ${current ? '<button id="rs-clear">仅移除本片口播风格</button>' : ''}
            </div>
        </div>
        <p id="rs-note" role="status" hidden></p>`;
    function note(text = '', error = false) {
        const el = $('#rs-note');
        el.hidden = !text;
        el.classList.toggle('rm-warning', error);
        el.textContent = text;
    }
    function show(style) {
        for (const key of Object.keys(video)) $('#rs-' + key).value = style[key];
    }
    function update() {
        const row = selected();
        $('#rs-revise').hidden = !row || versions.some(s => s.series_id === row.series_id && s.revision > row.revision);
        $('#rs-apply').disabled = !row || ['name','voice','avoid'].some(k => $('#rs-' + k).value.trim() !== row[k])
            || Object.entries(styleValues()).some(([k,v]) => row.video_style[k] !== v);
    }
    function pick() {
        const row = selected();
        for (const key of ['name', 'voice', 'avoid']) $('#rs-' + key).value = row?.[key] || '';
        show(row?.video_style || edit.video_style);
        note();
        update();
    }
    function choices(id) {
        $('#rs-version').innerHTML = '<option value="">新建风格</option>' +
            options(Object.fromEntries(versions.map(s => [s.id, s.name + ' · 第 ' + s.revision + ' 版'])), id);
        pick();
    }
    async function run(fn) {
        if (busy) return;
        busy = true;
        $('#rs-body').inert = true;
        $('#rs-account').disabled = true;
        note('正在处理…');
        try { await fn(); }
        catch (error) { note(error.message, true); }
        finally { busy = false; $('#rs-body').inert = false; $('#rs-account').disabled = false; }
    }
    async function refresh(id) {
        versions = [];
        choices('');
        $('#rs-samples').hidden = true;
        $('#rs-samples').open = false;
        $('#rs-list').replaceChildren();
        const accountId = $('#rs-account').value;
        const catalog = await api(url + '?account_id=' + encodeURIComponent(accountId));
        if (accountId !== $('#rs-account').value) return refresh('');
        versions = catalog.styles;
        choices(id);
        $('#rs-samples').hidden = !accountId;
        $('#rs-list').innerHTML = catalog.samples.map(s =>
            `<label><input type="checkbox" value="${esc(s.id)}">${esc(s.title)}</label>`).join('');
        $('#rs-analyze').disabled = catalog.samples.length < 3;
        if (catalog.samples.length < 3) $('#rs-list').insertAdjacentHTML('beforeend','<small>可用样本不足 3 条，可直接填写口播习惯。</small>');
    }
    dialog.oninput = () => { note(); update(); };
    dialog.onchange = event => {
        if (event.target.id === 'rs-account') return run(() => refresh(''));
        if (event.target.id === 'rs-version') pick();
    };
    dialog.onclick = event => {
        event.stopPropagation();
        const action = event.target.closest('button')?.id;
        if (!action || busy) return;
        if (action === 'rs-close') return dialog.close();
        if (action === 'rs-apply' || action === 'rs-clear') {
            dialog.close();
            apply(action === 'rs-clear' ? null : selected());
            return;
        }
        const account_id = $('#rs-account').value;
        if (action === 'rs-analyze') return run(async () => {
            const ids = [...dialog.querySelectorAll('#rs-list input:checked')].map(e => e.value);
            if (ids.length < 3 || ids.length > 5) throw new Error('请选择 3 至 5 条作品');
            const result = await send(url + '/analyze', {account_id, ids});
            $('#rs-voice').value = result.voice;
            show(result.video_style);
            $('#rs-samples').open = false;
            update();
            note(`已统计 ${result.sample_count} 条作品，语速来自 ${result.speed_count} 条，出镜来自 ${result.camera_count} 条。可继续修改，尚未保存。`);
        });
        if (action === 'rs-create' || action === 'rs-revise') return run(async () => {
            const name = $('#rs-name').value.trim(), voice = $('#rs-voice').value.trim();
            if (!name || !voice) throw new Error('请填写风格名称和口播习惯');
            const {style} = await send(url, {account_id, name, voice, avoid:$('#rs-avoid').value,
                video_style:styleValues(), base_id:action === 'rs-revise' ? selected().id : ''});
            versions.unshift(style);
            choices(style.id);
            note(`已保存第 ${style.revision} 版，尚未应用到本片。`);
        });
    };
    dialog.oncancel = event => {
        event.stopPropagation();
        if (busy) event.preventDefault();
    };
    dialog.onclose = () => dialog.remove();
    await run(() => refresh(current?.id));
    dialog.showModal();
};
