/* Match all shots locally. Only the chosen candidates are submitted as one edit. */
window.openRemakeStoryboard = async function ({modal, endpoint, send, esc, edit, jump, saved}) {
    const url = endpoint + '/remake/storyboard';
    const dialog = document.createElement('dialog');
    dialog.id = 'rm-board';
    dialog.className = 'rm-dialog';
    dialog.setAttribute('aria-label', '整片画面建议');
    const $ = selector => dialog.querySelector(selector);
    const lines = new Map(edit.lines.map((line, i) => [line.id, {line, number:i + 1}]));
    const actions = {match:'可替换', keep:'沿用', host:'全屏主播', inspect:'核对原片', replace:'建议补画面'};
    const chosen = new Map();
    const limit = 8;
    let rows = [], offset = 0, version = '', busy = false;
    dialog.innerHTML = `<div class="rm-row"><h2>整片画面建议</h2><button id="rb-back">返回分镜</button></div>
        <small>在本机按讲稿和待补画面查找，先预览再选用。请核对版本和事实依据。</small>
        <div class="rm-row"><label>优先版本<input id="rb-version" maxlength="60" placeholder="例如 V2.3"></label>
            <button id="rb-search">重新匹配</button>
            <label><input type="checkbox" id="rb-filter">只看建议调整</label></div>
        <div id="rb-summary" class="rm-row"></div>
        <section id="rb-list" class="rm-stack" aria-label="逐镜建议"></section>
        <footer class="rm-stack"><p id="rb-status" role="status" class="rm-warning" hidden></p>
            <div class="rm-row"><button id="rb-prev">上一页</button><span id="rb-page"></span><button id="rb-next">下一页</button>
                <button id="rb-clear">清空选择</button>
                <button id="rb-apply" class="rm-primary" disabled>应用并保存</button></div>
        </footer>`;
    const needsWork = r => !['keep','host'].includes(r.action);
    function status(message) {
        $('#rb-status').textContent = message;
        $('#rb-status').hidden = !message;
    }
    function update() {
        const count = chosen.size;
        $('#rb-apply').disabled = !count;
        $('#rb-apply').textContent = count ? '应用并保存 ' + count + ' 个镜头' : '应用并保存';
        $('#rb-clear').disabled = !count;
        $('#rb-version').disabled = $('#rb-search').disabled = !!count;
        dialog.querySelectorAll('[data-jump]').forEach(b => b.disabled = !!count);
        status(count ? '仅修改选中镜头，可一次撤销。要跳转或重新匹配，请先应用或清空选择。' : '');
    }
    function card(item, j, i) {
        const src = endpoint + (item.source === 'draft' ? '/cutaway-assets/' : '/remake/library/') + encodeURIComponent(item.id);
        const video = item.kind === 'video';
        const preview = video ? `<video controls muted playsinline preload="metadata" src="${src}"></video>` :
            `<img src="${src}" alt="${esc(item.name)}" loading="lazy">`;
        return `<div class="rb-choice rm-col">${preview}
            <label><input type="checkbox" data-pick="${j}" data-row="${i}" ${chosen.get(i) === j ? 'checked' : ''}>
                ${j ? '备选' : '首选'} · ${esc(item.name)}</label>
            <small>${item.source === 'draft' ? '本稿' : '我的素材'} · ${video ? item.duration_sec + ' 秒' : '图片'}${item.product_version ? ' · ' + esc(item.product_version) : ''}</small>
            <small>${esc(item.reasons.join(' · '))}</small></div>`;
    }
    function article(i) {
        const r = rows[i];
        const {line, number} = lines.get(r.line_id);
        const shot = line.shots[r.index];
        const layout = r.presenter === 'hidden' ? '仅旁白' : shot.position === 'left' ? '左小窗' : '右小窗';
        const where = r.interval;
        return `<article class="rm-stack"><div class="rm-row">
            <b>第 ${number} 段 · ${esc(line.role)}${line.shots.length > 1 ? ' · 镜头 ' + (r.index + 1) : ''}</b>
            <strong>${actions[r.action]}</strong><small>约 ${r.duration_sec} 秒${r.candidates.length ? ' · 选用后' + layout : ''}</small>
            <button data-jump="${i}">${where ? '检查原片 ' + where.start_sec + '–' + where.end_sec + ' 秒' : '查看分镜'}</button></div>
            <p>${esc((shot.need || line.text || '待补口播').slice(0, 150))}</p>
            <small>${esc(r.reason)}${r.action === 'replace' ? '，未匹配到素材。可上传录屏、截图或改用字卡。' : ''}</small>
            ${r.candidates.length ? `<div class="rb-options">${r.candidates.map((c,j) => card(c,j,i)).join('')}</div>` : ''}</article>`;
    }
    function paint() {
        const ids = rows.flatMap((r,i) => !$('#rb-filter').checked || needsWork(r) ? [i] : []);
        $('#rb-summary').textContent = '共 ' + rows.length + ' 个镜头 · 可替换 ' + rows.filter(r => r.candidates.length).length +
            ' · 可检查原片 ' + rows.filter(r => r.interval).length + ' · 建议补画面 ' + rows.filter(r => r.action === 'replace').length;
        $('#rb-list').innerHTML = ids.slice(offset,offset+limit).map(article).join('') || '<p>当前没有需调整的镜头。</p>';
        $('#rb-prev').hidden = offset === 0;
        $('#rb-next').hidden = offset + limit >= ids.length;
        $('#rb-page').textContent = ids.length > limit ? (offset / limit + 1) + ' / ' + Math.ceil(ids.length / limit) : '';
        $('#rb-list').scrollTop = 0;
        update();
    }
    async function lookup() {
        const product = $('#rb-version').value.trim();
        const data = await send(url, {version:edit.version, product_version:product});
        version = product;
        rows = data.rows;
        offset = 0;
        paint();
    }
    async function run(task) {
        busy = dialog.inert = true;
        status('正在核对分镜与素材…');
        try { await task(); }
        catch (error) { status(error.message || '操作未完成，请重新匹配'); }
        finally { busy = dialog.inert = false; }
    }
    dialog.onchange = e => {
        e.stopPropagation();
        const input = e.target;
        if (input.id === 'rb-filter') { offset = 0; paint(); }
        if (input.dataset.pick == null) return;
        const i = Number(input.dataset.row);
        if (input.checked) chosen.set(i, Number(input.dataset.pick));
        else chosen.delete(i);
        dialog.querySelectorAll('[data-row="' + i + '"]').forEach(el => {
            el.checked = Number(el.dataset.pick) === chosen.get(i);
        });
        update();
    };
    dialog.oninput = e => e.stopPropagation();
    dialog.onclick = e => {
        e.stopPropagation();
        const b = e.target.closest('button');
        if (busy || !b) return;
        if (b.id === 'rb-back') return dialog.close();
        if (b.id === 'rb-search') return run(lookup);
        if (b.id === 'rb-clear') { chosen.clear(); paint(); }
        if (['rb-prev','rb-next'].includes(b.id)) { offset += b.id === 'rb-next' ? limit : -limit; paint(); }
        if (b.dataset.jump != null) {
            dialog.close();
            jump(rows[Number(b.dataset.jump)]);
        }
        if (b.id === 'rb-apply') return run(async () => {
            const choices = [...chosen].map(([i,j]) => {
                const {line_id, index, candidates} = rows[i];
                const {source,id} = candidates[j];
                return {line_id,index,source,id};
            });
            await send(url + '/apply', {version:edit.version, product_version:version, confirm:true, choices});
            dialog.close();
            saved(choices[0]);
        });
    };
    dialog.oncancel = e => { e.stopPropagation(); if (busy) e.preventDefault(); };
    dialog.onclose = () => dialog.remove();
    await lookup();
    modal.append(dialog);
    dialog.showModal();
};
