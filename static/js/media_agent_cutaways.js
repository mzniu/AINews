(function () {
    'use strict';

    window.openCutawayEditor = function ({job, index, row, line, pack, api, escapeAttr: esc, hasAudio, refreshed}) {
        const url = '/api/premium-videos/' + encodeURIComponent(job.id);
        const assets = pack.cutaway_assets || [];
        const images = pack.images || [];
        const base = () => ({kind: 'base', weight: 1});
        const copy = list => list.map(s => ({...s}));
        const initial = row.shots.length ? row.shots : [base()];
        let shots = copy(initial);
        const broken = new Map();
        shots.forEach((shot, i) => {
            if (row.shot_issues[i] && shot.kind !== 'missing') broken.set(shot, row.shot_issues[i]);
        });
        const unresolved = s => s.kind === 'missing' || broken.has(s);
        let active = Math.max(0, shots.findIndex(unresolved));
        let busy = false;
        let playing = false;
        let animation = 0;
        let playbackId = 0;
        let libraryChanged = false;
        let discard = false;
        const audio = hasAudio && !row.estimated ? new Audio(url + '/lines/' + encodeURIComponent(row.id) + '/audio') : null;
        const assetFor = s => assets.find(a => a.id === s.asset_id);
        const origin = s => s.kind === 'asset' ? 'asset/' + s.asset_id : s.kind === 'image' ? 'image/' + s.image_id : s.kind;
        const seconds = value => Number(value.toFixed(2)) + ' 秒';
        const kind = s => ({base: '主画面', image: '资料配图', missing: '待补素材', asset: assetFor(s)?.kind === 'video' ? '录屏' : '自有图片'}[s.kind]);
        const ranges = () => {
            const total = shots.reduce((sum, s) => sum + s.weight, 0);
            let elapsed = 0;
            return shots.map(s => {
                const start = elapsed / total * row.duration_sec;
                elapsed += s.weight;
                return {start, end: elapsed / total * row.duration_sec};
            });
        };
        const dialog = document.createElement('dialog');
        dialog.setAttribute('aria-label', '编辑镜头');
        dialog.className = 'ma-cut';
        dialog.innerHTML = `
            <header><div><h2>编辑镜头</h2><small>第 ${index + 1} 句 · ${row.estimated ? '预计 ' : ''}${seconds(row.duration_sec)}</small></div>
                <button type="button" class="ma-btn" data-act="cancel">取消</button></header>
            <div class="mc-scroll">
                <p class="mc-script">${esc(line.text)}</p>
                ${row.restricted ? `<p class="mc-warn">${esc(row.restricted)}，请恢复主画面。</p>` : ''}
                ${row.suggestion.length && !row.restricted ? `<div class="mc-advice">
                    <span>分镜建议 · ${row.suggestion.map(s => esc(s.need || kind(s))).join(' → ')}</span>
                    <button type="button" class="ma-btn" data-act="suggest">采用建议</button></div>` : ''}
                <div class="mc-row"><strong>画面顺序</strong>
                    <button type="button" class="ma-btn" data-act="play">${audio ? '配音预览' : '顺序预览'}</button>
                    <button type="button" class="ma-btn" data-act="add">＋ 添加镜头</button>
                </div>
                <div class="mc-timeline" aria-label="镜头顺序"></div>
                <div class="mc-grid">
                    <div class="mc-player"><div class="mc-preview"></div><div class="mc-time"></div></div>
                    <div class="mc-settings"></div>
                </div>
                <details class="mc-library" hidden></details>
                <div class="mc-note">这里预览画面顺序，模板和主播以成片为准。请上传自制或已授权的 PNG、JPG、WebP 或 MP4、MOV、WebM。每个文件最多 200 MB，录屏最长 3 分钟，自动静音。</div>
                <input hidden type="file" accept=".png,.jpg,.jpeg,.webp,.mp4,.mov,.webm">
            </div>
            <footer><div class="mc-feedback" role="status" aria-live="polite"></div>
                <div class="mc-row"><button type="button" class="ma-btn" data-act="reset">恢复主画面</button>
                <button type="button" class="ma-btn ma-btn-primary" data-act="save">保存镜头</button></div></footer>`;
        document.body.append(dialog);
        const el = selector => dialog.querySelector(selector);
        const action = key => el('[data-act="' + key + '"]');
        const file = el('input[type="file"]');
        const feedback = (text, warn = false) => {
            el('.mc-feedback').textContent = text;
            el('.mc-feedback').classList.toggle('mc-warn', warn);
        };
        const tell = err => feedback(typeof err.detail === 'string' ? err.detail : err.status === 422 ?
            '请检查时长、视频起点和缺口说明。' : err.message || '操作失败，请重试', true);

        function preview(shot, offset = 0) {
            const host = el('.mc-preview');
            const asset = assetFor(shot);
            const imageId = shot.kind === 'image' ? shot.image_id : shot.kind === 'base' ? line.visual?.image_id : '';
            const media = shot.kind === 'asset' ? url + '/cutaway-assets/' + encodeURIComponent(shot.asset_id)
                : imageId ? url + '/images/' + encodeURIComponent(imageId) : '';
            const caption = shot.kind === 'missing' ? shot.need : line.visual?.text || line.text;
            if (asset?.kind === 'video') {
                host.innerHTML = `<video ${playing ? '' : 'controls'} muted playsinline preload="auto" src="${media}"></video>`;
                const video = host.querySelector('video');
                video.muted = true;
                video.currentTime = Math.min((shot.trim_sec || 0) + offset, Math.max(0, asset.duration_sec - 1 / 24));
                if (playing) video.play().catch(() => {});
            } else if (media) {
                host.innerHTML = `<img src="${media}" alt="${esc(asset?.name || '当前镜头画面')}">`;
            } else {
                host.innerHTML = `<div><small>${esc(kind(shot))}</small><strong>${esc(caption)}</strong></div>`;
            }
            const element = host.querySelector('video,img');
            if (element) element.onerror = () => {
                if (host.contains(element)) host.textContent = '素材无法预览，请更换文件或恢复主画面。';
            };
        }

        function timeline() {
            const ticks = ranges();
            el('.mc-timeline').innerHTML = shots.map((s, i) => `
                <button type="button" data-shot="${i}" data-kind="${unresolved(s) ? 'missing' : s.kind}" aria-pressed="${active === i}"
                    style="flex-grow:${s.weight}"><b>${i + 1} · ${broken.has(s) ? '文件缺失' : kind(s)}</b>
                    <span>${seconds(ticks[i].end - ticks[i].start)}</span></button>`).join('');
            const tick = ticks[active];
            el('.mc-time').textContent = `镜头 ${active + 1}　${seconds(tick.start)} – ${seconds(tick.end)}`;
        }

        function paintLibrary() {
            const library = el('.mc-library');
            library.hidden = !assets.length;
            library.innerHTML = `<summary>本作品上传的素材 · ${assets.length}</summary>` + assets.map((asset, index) => {
                const lines = job.cutaway_editor.flatMap((track, i) =>
                    track.shots.some(s => s.asset_id === asset.id) ? [i + 1] : []);
                const use = lines.length ? `第 ${lines.join('、')} 句已使用，请先替换并保存`
                    : shots.some(s => s.asset_id === asset.id) ? '当前镜头使用中' : '未使用';
                return `<div class="mc-row"><span>${esc(asset.name)}<small>${use}</small></span>
                    <button type="button" class="ma-btn" data-act="delete" data-index="${index}"
                    ${use === '未使用' ? '' : 'disabled'}>删除素材</button></div>`;
            }).join('');
        }

        function recordingHint() {
            const hint = el('.mc-hold');
            if (!hint) return;
            const shot = shots[active];
            const tick = ranges()[active];
            const hold = tick.end - tick.start - assetFor(shot).duration_sec + (shot.trim_sec || 0);
            hint.textContent = hold >= 1 / 24 ? `末尾将定格 ${seconds(hold)}。` : '';
        }

        function paint() {
            discard = false;
            action('cancel').textContent = '取消';
            action('add').disabled = shots.length >= 12 || Boolean(row.restricted);
            const shot = shots[active];
            const asset = assetFor(shot);
            const video = asset?.kind === 'video';
            const options = [['base', '主画面'], ['missing', '待补素材'],
                ...assets.map(a => ['asset/' + a.id, (a.kind === 'video' ? '视频 · ' : '图片 · ') + a.name]),
                ...images.map((img, i) => ['image/' + img.id, '资料 ' + (i + 1) + ' · ' + (img.description || img.source_title || img.title || '配图')])];
            if (broken.has(shot) && !options.some(([value]) => value === origin(shot))) {
                options.unshift([origin(shot), '文件缺失，请更换']);
            }
            const selector = options.map(([value, name]) => `<option value="${esc(value)}" ${origin(shot) === value ? 'selected' : ''}>${esc(name)}</option>`).join('');
            const open = shots.filter(s => s.kind === 'missing').length;
            const changed = row.requires_confirmation;
            const problem = broken.get(shot) || broken.get(shots.find(s => broken.has(s)));
            feedback(problem || (open ? `还有 ${open} 个镜头待补，可先保存。` : changed ? '口播或来源已更改，保存即确认。' : '只更换画面，保留配音和数字人。'), Boolean(problem || open || changed));
            el('.mc-settings').innerHTML = `
                <label>画面来源<select name="origin">${selector}</select></label>
                <button type="button" class="ma-btn mc-upload" data-act="upload">上传图片或录屏</button>
                ${shot.kind === 'missing' ? `<label>缺口说明<input name="need" maxlength="100" required value="${esc(shot.need)}"></label>` : ''}
                <div class="mc-numbers"><label>时长权重<input type="number" name="weight" min="0.01" max="10000" step="any" required value="${shot.weight}"></label>
                ${video ? `<label>起点（秒）<input type="number" name="trim_sec" min="0" max="${Math.max(0,asset.duration_sec - .001)}" step="any" required value="${shot.trim_sec || 0}"></label>` : ''}</div>
                <small>按权重比例分配本句时长。${video ? '录屏全长 ' + seconds(asset.duration_sec) + '。<b class="mc-hold"></b>' : ''}</small>
                <div class="mc-row">
                    <button type="button" class="ma-btn" data-act="left" ${active ? '' : 'disabled'}>前移</button>
                    <button type="button" class="ma-btn" data-act="right" ${active + 1 < shots.length ? '' : 'disabled'}>后移</button>
                    <button type="button" class="ma-btn" data-act="remove">移除镜头</button>
                </div>`;
            if (row.restricted) el('.mc-settings').querySelectorAll('button,input,select').forEach(b => b.disabled = true);
            paintLibrary();
            recordingHint();
            timeline();
            el('[data-shot][aria-pressed="true"]').scrollIntoView({block: 'nearest', inline: 'nearest'});
            preview(shot);
        }

        function valid() {
            for (const input of dialog.querySelectorAll('.mc-settings input')) {
                if (!input.reportValidity()) return false;
                if (input.name === 'need' && !input.value.trim()) {
                    feedback('请描述需要补充的素材。', true);
                    input.focus();
                    return false;
                }
            }
            return true;
        }

        function stop() {
            if (!playing) return;
            ++playbackId;
            cancelAnimationFrame(animation);
            playing = false;
            audio?.pause();
            action('play').textContent = audio ? '配音预览' : '顺序预览';
            el('.mc-settings').inert = false;
            el('.mc-library').inert = false;
            paint();
        }

        function play() {
            playing = true;
            const id = ++playbackId;
            el('.mc-settings').inert = true;
            el('.mc-library').inert = true;
            action('play').textContent = '停止预览';
            const ticks = ranges();
            let start = performance.now();
            let followAudio = Boolean(audio);
            active = -1;
            if (audio) {
                audio.currentTime = 0;
                audio.playbackRate = job.production_mode === 'digital_human_news' ? 1.15 : 1;
                audio.play().catch(() => {
                    if (id !== playbackId) return;
                    followAudio = false;
                    start = performance.now();
                    feedback('配音暂不可用，继续预览画面。', true);
                });
            }
            function step(now) {
                const elapsed = followAudio ? audio.currentTime / audio.playbackRate : Math.max(0, (now - start) / 1000);
                const i = ticks.findIndex(tick => elapsed < tick.end);
                if (i < 0 || (followAudio && audio.ended)) {
                    stop();
                    return;
                }
                if (i !== active) {
                    active = i;
                    timeline();
                    el('[aria-pressed="true"]').scrollIntoView({block: 'nearest', inline: 'nearest'});
                    preview(shots[i], elapsed - ticks[i].start);
                }
                const recording = el('video');
                if (recording && recording.readyState >= 1 && !recording.seeking) {
                    const local = Math.min((shots[i].trim_sec || 0) + elapsed - ticks[i].start, recording.duration - 1 / 24);
                    if (Math.abs(recording.currentTime - local) > .15) recording.currentTime = Math.max(0, local);
                }
                el('.mc-time').textContent = `镜头 ${i + 1}　${seconds(elapsed)} / ${seconds(row.duration_sec)}`;
                animation = requestAnimationFrame(step);
            }
            step(start);
        }

        async function request(message, fn) {
            if (busy) return;
            busy = true;
            feedback(message);
            dialog.setAttribute('aria-busy', 'true');
            el('.mc-scroll').inert = true;
            action('save').disabled = action('cancel').disabled = action('reset').disabled = true;
            try {
                await fn();
            } catch (err) {
                tell(err);
            } finally {
                busy = false;
                dialog.removeAttribute('aria-busy');
                el('.mc-scroll').inert = false;
                action('save').disabled = action('cancel').disabled = action('reset').disabled = false;
            }
        }

        function replace(value) {
            const [type, id] = value.split('/');
            const shot = {kind: type, weight: shots[active].weight};
            if (type === 'asset') shot.asset_id = id;
            if (type === 'image') shot.image_id = id;
            if (type === 'missing') shot.need = '补充自制图片或录屏';
            shots[active] = shot;
            paint();
        }

        file.onchange = async () => {
            const selected = file.files[0];
            file.value = '';
            if (!selected) return;
            if (selected.size > 200 * 1024 * 1024) return feedback('单个文件不能超过 200 MB。', true);
            const form = new FormData();
            form.append('file', selected);
            await request('正在本地处理素材…', async () => {
                const {asset} = await api(url + '/cutaway-assets', {method: 'POST', body: form});
                assets.push(asset);
                libraryChanged = true;
                replace('asset/' + asset.id);
            });
        };
        dialog.oninput = ({target}) => {
            discard = false;
            action('cancel').textContent = '取消';
            if (!target.validity?.valid || !target.name || target.name === 'origin') return;
            shots[active][target.name] = target.name === 'need' ? target.value : Number(target.value);
            if (target.name === 'weight') timeline();
            if (target.name === 'trim_sec' && el('video')) el('video').currentTime = Number(target.value);
            recordingHint();
        };
        dialog.onchange = ({target}) => {
            if (target.name === 'origin') replace(target.value);
        };
        function cancel() {
            stop();
            if (!discard && JSON.stringify(initial) !== JSON.stringify(shots)) {
                discard = true;
                feedback(libraryChanged ? '放弃镜头改动？已上传的文件会保留在本作品。' : '放弃本次镜头改动？', true);
                action('cancel').textContent = '放弃改动';
                return;
            }
            dialog.close();
            if (libraryChanged) refreshed().catch(() => {});
        }
        dialog.oncancel = e => { e.preventDefault(); if (!busy) cancel(); };
        dialog.onclose = () => {
            ++playbackId;
            cancelAnimationFrame(animation);
            audio?.pause();
            dialog.remove();
        };
        dialog.onclick = event => {
            const btn = event.target.closest('button');
            if (!btn || busy) return;
            const act = btn.dataset.act;
            if (act === 'cancel') return cancel();
            if (playing) {
                stop();
                if (act === 'play') return;
            }
            if (!['reset', 'remove', 'suggest', 'upload'].includes(act) && !valid()) return;
            if (act === 'play') return play();
            if (act === 'upload') return file.click();
            if (act === 'delete') {
                const index = Number(btn.dataset.index);
                const asset = assets[index];
                if (!btn.hasAttribute('data-confirm')) {
                    el('.mc-library [data-confirm]')?.removeAttribute('data-confirm');
                    el('.mc-library').querySelectorAll('button').forEach(button => button.textContent = '删除素材');
                    btn.dataset.confirm = 'true';
                    btn.textContent = '确认删除';
                    return feedback('将从本作品永久删除「' + asset.name + '」。', true);
                }
                return request('正在删除…', async () => {
                    await api(url + '/cutaway-assets/' + encodeURIComponent(asset.id), {method: 'DELETE'});
                    assets.splice(index, 1);
                    libraryChanged = true;
                    paint();
                    feedback('已从本作品删除素材。');
                });
            }
            if (act === 'save') {
                return request('正在保存…', async () => {
                    await api(url + '/cutaways', {
                        method: 'PUT', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({line_id: row.id, version: row.version, shots}),
                    });
                    await refreshed();
                    dialog.close();
                });
            }
            if (btn.hasAttribute('data-shot')) active = Number(btn.dataset.shot);
            if (act === 'suggest') {
                shots = copy(row.suggestion);
                active = Math.max(0, shots.findIndex(s => s.kind === 'missing'));
            }
            if (act === 'reset') { shots = [base()]; active = 0; }
            if (act === 'add') shots.splice(++active, 0, {kind: 'missing', need: '补充自制图片或录屏', weight: 1});
            if (act === 'remove') {
                shots.splice(active, 1);
                if (!shots.length) shots = [base()];
                active = Math.min(active, shots.length - 1);
            }
            if (act === 'left' || act === 'right') {
                const to = active + (act === 'left' ? -1 : 1);
                [shots[active], shots[to]] = [shots[to], shots[active]];
                active = to;
            }
            paint();
        };
        dialog.showModal();
        paint();
    };
})();
