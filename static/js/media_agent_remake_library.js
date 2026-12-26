/* Files only leave the private draft through an explicit, bounded copy. */
window.openRemakeLibrary = function ({modal, api, send, endpoint, version, esc, asset, trim, query, duration, apply}) {
    const dialog = document.createElement('dialog');
    dialog.className = 'rm-dialog';
    dialog.id = 'rm-library';
    dialog.setAttribute('aria-label', '我的素材');
    modal.append(dialog);
    const $ = id => dialog.querySelector(id);
    const url = endpoint + '/remake/library';
    const media = (row, src) => row.kind === 'image'
        ? `<img src="${src}" alt="${esc(row.name)}">`
        : `<video muted controls playsinline preload="metadata" src="${src}"></video>`;
    let active = false, offset = 0, browse = false;
    dialog.innerHTML = `<div class="rm-row"><h2>${asset ? '加入我的素材' : '我的素材'}</h2>
        <button data-close>返回分镜</button></div>
        <p id="rl-status" role="status" class="rm-warning" hidden></p>
        <div class="rm-stack" id="rl-body"></div>`;
    function status(text) {
        $('#rl-status').textContent = text;
        $('#rl-status').hidden = !text;
    }
    async function run(task, text) {
        if (active) return;
        active = true;
        $('#rl-body').inert = true;
        status(text);
        try { await task(); status(''); }
        catch (error) { status(error.message); }
        finally { active = false; $('#rl-body').inert = false; }
    }
    function shareForm() {
        $('#rl-body').innerHTML = `<small>创建独立副本，其他作品可以检索和使用。原稿中的素材会保留。</small>
            ${media(asset, endpoint + '/cutaway-assets/' + encodeURIComponent(asset.id))}
            ${asset.kind === 'video' ? `<div class="rm-row">
                <label>入点（秒）<input type="number" id="rl-in" value="${trim || 0}" min="0" step="any"></label>
                <button data-mark="in">当前帧开始</button>
                <label>出点（秒）<input type="number" id="rl-out" value="${asset.duration_sec}" step="any"></label>
                <button data-mark="out">当前帧结束</button></div>` : ''}
            <label class="rm-col">素材名称<input id="rl-name" maxlength="120" value="${esc(asset.name.slice(0,120))}"></label>
            <label class="rm-col">画面动作和标签<input id="rl-tags" maxlength="300" placeholder="例如，选择文件、保存按钮、成功提示"></label>
            <label>产品版本<input id="rl-product" maxlength="60" placeholder="例如，1.1.41"></label>
            <label><input type="checkbox" id="rl-rights">我有权在其他作品中使用所选画面</label>
            <button class="rm-primary" id="rl-confirm" disabled>确认入库</button>`;
        $('#rl-rights').onchange = () => $('#rl-confirm').disabled = !$('#rl-rights').checked;
        if ($('video') && trim) $('video').currentTime = trim;
    }
    function lookup() {
        return run(async () => {
            const data = await send(url + '/search', {query:$('#rl-query').value, product_version:$('#rl-version').value,
                duration_sec:duration, browse, offset});
            const rows = data.items;
            $('#rl-results').innerHTML = rows.map((row, i) => `<article class="rm-stack">
                <b>${browse ? '' : i ? '备选 · ' : '首选 · '}${esc(row.name)}</b>
                ${media(row, url + '/' + encodeURIComponent(row.id))}
                <small>${row.kind === 'video' ? '静音视频 · ' + row.duration_sec + ' 秒' : '图片'} · ${esc(row.product_version || '未标版本')}</small>
                ${row.tags ? `<small>${esc(row.tags)}</small>` : ''}
                <small>${esc(row.reasons.join(' · '))}</small>
                <div class="rm-row"><button class="rm-primary" data-use="${row.id}">使用此素材</button>
                <button data-remove="${row.id}">移出</button></div>
                <div class="rm-stack" hidden><small>将从我的素材中移除，已有作品内的副本保留。</small>
                <div class="rm-row"><button data-cancel>取消</button><button data-delete="${row.id}">确认移出</button></div></div>
            </article>`).join('');
            $('#rl-result-title').textContent = rows.length ? (browse ? `第 ${offset+1}–${offset+rows.length} 项，共 ${data.total} 项` : '按本段画面需求推荐')
                : '未找到匹配素材。可以更改关键词，或在分镜里上传后加入我的素材。';
            $('#rl-prev').hidden = !browse || !offset;
            $('#rl-next').hidden = !browse || offset+rows.length >= data.total;
        }, '在本机查找画面…');
    }
    function searchForm() {
        $('#rl-body').innerHTML = `<small>当前镜头约 ${duration} 秒。只查找已主动入库的素材，画面匹配不能证明实测结果。</small>
            <div class="rm-row"><label>关键词<input type="search" id="rl-query" maxlength="300" value="${esc(query.slice(0,300))}"></label>
            <label>优先版本<input id="rl-version" maxlength="60"></label>
            <button id="rl-search" class="rm-primary">查找素材</button><button id="rl-browse">浏览全部</button></div>
            <h3 id="rl-result-title"></h3><div id="rl-results"></div>
            <div class="rm-row"><button id="rl-prev" hidden>上一页</button><button id="rl-next" hidden>下一页</button></div>`;
        lookup();
    }
    dialog.onclick = async event => {
        event.stopPropagation();
        const button = event.target.closest('button');
        if (!button || active) return;
        const data = button.dataset;
        if ('close' in data) return dialog.close();
        if (data.mark) $('#rl-' + data.mark).value = $('video').currentTime.toFixed(4);
        if (button.id === 'rl-confirm') return run(async () => {
            if (asset.kind === 'video' && !($('#rl-in').valueAsNumber >= 0 &&
                $('#rl-out').valueAsNumber > $('#rl-in').valueAsNumber && $('#rl-out').valueAsNumber <= asset.duration_sec)) {
                throw new Error('请填写完整的入点和出点，并确保位于视频范围内');
            }
            await send(url, {version, asset_id:asset.id, confirm:$('#rl-rights').checked, name:$('#rl-name').value,
                tags:$('#rl-tags').value, product_version:$('#rl-product').value,
                start_sec:$('#rl-in')?.valueAsNumber ?? 0, end_sec:$('#rl-out')?.valueAsNumber});
            $('#rl-body').innerHTML = '<b>已加入我的素材</b><p>在其他作品的镜头里点「我的素材」即可查找和使用。</p>';
        }, '正在保存选定画面…');
        if (['rl-search','rl-browse'].includes(button.id)) {
            browse = button.id === 'rl-browse';
            if (browse) $('#rl-query').value = '';
            offset = 0;
            return lookup();
        }
        if (['rl-next','rl-prev'].includes(button.id)) {
            offset += button.id === 'rl-next' ? 12 : -12;
            return lookup();
        }
        if (data.use) return run(async () => {
            const result = await send(url + '/' + data.use + '/use', {version});
            dialog.close();
            apply(result.asset);
        }, '正在复制到当前作品…');
        if (data.remove) button.parentElement.nextElementSibling.hidden = false;
        if ('cancel' in data) button.parentElement.parentElement.hidden = true;
        if (data.delete) {
            await run(async () => {
                const video = button.closest('article').querySelector('video');
                if (video) {
                    video.pause();
                    video.removeAttribute('src');
                    video.load();
                }
                await api(url + '/' + data.delete, {method:'DELETE'});
                button.closest('article').remove();
            }, '移出我的素材…');
            if (!button.isConnected) { offset = 0; await lookup(); }
        }
    };
    dialog.oncancel = event => {
        event.stopPropagation();
        if (active) event.preventDefault();
    };
    dialog.onclose = () => dialog.remove();
    if (asset) shareForm(); else searchForm();
    dialog.showModal();
};
