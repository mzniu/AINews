// Local video direction. The server derives the shot list from the selected source.
window.createVideoRecipes = function ({
    api, escapeAttr: esc, active, materialPack, productionMode, changeReference, chooseArticle,
    openWork, stageRecipe, pickReference, showError,
}) {
    const base = '/api/premium-videos/';
    const libraryUrl = base + 'video-recipes';
    const presets = {classic: '原有模板', signal: '蓝调科技', paper: '浅色专栏', ember: '暖色聚焦'};
    const cues = {
        opening: ['开场方式', {auto: '随选题', question: '提问开场', result: '先给结果', scenario: '场景切入'}],
        tone: ['表达语气', {auto: '随选题', calm: '沉稳讲解', brisk: '短句明快', friendly: '自然亲切'}],
        speed: ['语速建议', {auto: '随节奏', slow: '放慢讲述', fast: '加快讲述'}],
        ending: ['收尾方式', {auto: '随选题', summary: '一句总结', action: '行动建议', discussion: '引导讨论'}],
    };
    const defaults = {preset: 'classic', caption: 'standard', transition: 'cut'};
    const styleOf = job => {
        const pack = materialPack(job);
        return pack.video_style || pack.reference?.video_style || defaults;
    };
    const write = (url, body, method = 'POST') => api(url, {
        method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const button = (key, label, primary = false) =>
        `<button type="button" data-do="${key}" class="ma-btn${primary ? ' ma-btn-primary' : ''}">${label}</button>`;
    const option = (key, label, choices, value) => `<label>${label}<select name="${key}">${
        Object.entries(choices).map(([id, text]) =>
            `<option value="${id}"${id === value ? ' selected' : ''}>${text}</option>`).join('')
    }</select></label>`;
    const seconds = n => Number(n.toFixed(2)) + ' 秒';
    const duration = (target, label) => `<label>${label}<input name="target_sec" min="10" max="180" required
        type="number" value="${Math.max(10, Math.min(180, Math.round(target)))}"></label>`;
    const summary = item => Object.entries(cues).map(([key, [, choices]]) => {
        const id = item.direction?.[key];
        return id && id !== 'auto' ? choices[id] : '';
    }).filter(Boolean).join(' · ') || '按选题安排开场、语气和收尾';

    async function ready(id) {
        const work = active();
        if (!work || id !== work.id || work.pending) return false;
        if (work.waitForScript && !await work.waitForScript()) return false;
        return active()?.id === id && !active().pending;
    }

    // A new view gets its own event handlers. Slow reads cannot repaint a closed or replaced view.
    let dialog;
    let revision = 0;
    let writing = false;
    const find = selector => dialog.querySelector(selector);
    const val = key => find(`[name="${key}"]`)?.value;
    const visible = token => dialog?.open && token === revision;
    function close() {
        revision++;
        dialog?.close();
        dialog?.remove();
        dialog = null;
    }
    function view(title, body, foot = '') {
        if (!dialog) {
            dialog = document.createElement('dialog');
            dialog.className = 'vr-modal';
            dialog.setAttribute('aria-labelledby', 'vr-title');
            dialog.oncancel = e => {
                e.preventDefault();
                if (!writing) close();
            };
            document.body.append(dialog);
        }
        dialog.innerHTML = `<header><h2 id="vr-title">${esc(title)}</h2>
                <button type="button" class="vr-x" data-do="close" aria-label="关闭">×</button></header>
            <div class="vr-body">${body}</div><p class="vr-error" role="alert"></p>
            <footer>${foot}</footer>`;
        if (!dialog.open) dialog.showModal();
        find('[data-do="close"]').onclick = close;
        return ++revision;
    }
    function warn(error) {
        if (dialog?.open) find('.vr-error').textContent = error.message || '操作没有完成，请重试';
        else showError(error);
    }
    function on(key, handler, lock = false, form = null) {
        const target = find(`[data-do="${key}"]`);
        if (!target) return;
        target.onclick = async () => {
            if (writing || (form && !form.reportValidity())) return;
            const token = revision;
            const enabled = lock ? [...dialog.querySelectorAll('button:enabled,select:enabled,input:enabled')] : [];
            if (lock) {
                writing = true;
                enabled.forEach(el => { el.disabled = true; });
            }
            try {
                await handler();
            } catch (error) {
                if (visible(token)) warn(error);
            } finally {
                if (lock) {
                    writing = false;
                    enabled.forEach(el => { el.disabled = false; });
                }
            }
        };
    }
    function swatch(key) {
        return `<span class="vr-poster" data-palette="${key}" aria-hidden="true">
            <b>创作手记</b><span>01 / 06</span><i></i><em>从一个问题开始</em></span>`;
    }
    function styleInputs(style) {
        return `<fieldset class="vr-palettes"><legend>画面风格</legend>
            ${Object.entries(presets).map(([key, label]) => `<label title="${label}">
                <input type="radio" name="preset" value="${key}" ${style.preset === key ? 'checked' : ''}>
                ${swatch(key)}<span>${label}</span></label>`).join('')}</fieldset>
            <div class="vr-two">
            ${option('caption', '字幕尺寸', {standard: '标准字幕', large: '大字幕'}, style.caption)}
            ${option('transition', '画面入场', {cut: '跟随分镜', soft: '柔和入场'}, style.transition)}
            </div>`;
    }
    function chosenStyle() {
        return {preset: find('[name=preset]:checked').value, caption: val('caption'), transition: val('transition')};
    }
    function editStyle(job) {
        const style = styleOf(job);
        view('视频样式', `<div class="vr-stack">${styleInputs(style)}
            <p>上方为配色示意。样式适用于普通快讯和数字人口播，保留配音、口型和镜头编排。</p>
            ${job.video_url ? '<p class="vr-callout">更改后需重新出片。已排期的视频保持原样。</p>' : ''}</div>`,
            button('reset', '恢复默认') + button('apply', '应用样式', true));
        on('reset', () => {
            find('[name=preset][value=classic]').checked = true;
            find('[name=caption]').value = defaults.caption;
            find('[name=transition]').value = defaults.transition;
        });
        on('apply', async () => {
            await write(base + encodeURIComponent(job.id) + '/video-style', chosenStyle(), 'PUT');
            if (active()?.id === job.id) await openWork(job.id);
            close();
        }, true);
    }

    function segments(item, editable) {
        return `<div class="vr-timing">
            <div class="vr-row"><strong>镜头节奏</strong><span>${item.shots.length} 段${item.estimated ? ' · 时长估算' : ''}${editable && item.shots.length > 4 ? ' · 可滚动查看' : ''}</span></div>
            <div class="vr-bar" aria-hidden="true">${item.shots.map(() => '<i></i>').join('')}</div>
            ${editable ? '<p>调整各段权重，总时长按比例分配。实际时长以配音为准。</p>' : ''}
            <ol>${item.shots.map((shot, i) => `<li><small>${String(i+1).padStart(2, '0')}</small>
                <span>${esc(shot.role)}${shot.method ? `<small>${esc(shot.method)}</small>` : ''}</span>
                ${editable ? `<input name="weight" type="number" aria-label="第 ${i+1} 段权重" min="0.001" max="100000"
                     step="any" required value="${Math.max(.001, Number((shot.end-shot.start).toFixed(3)))}">` : ''}
                <output></output></li>`).join('')}</ol></div>`;
    }
    function bindTiming(item) {
        const inputs = [...dialog.querySelectorAll('[name=weight]')];
        const bars = dialog.querySelectorAll('.vr-bar i');
        const labels = dialog.querySelectorAll('.vr-timing output');
        const recalc = () => {
            const weights = inputs.length ? inputs.map(n => Math.max(0, Number(n.value))) : item.shots.map(s => s.end-s.start);
            const total = weights.reduce((a, b) => a + b, 0);
            labels.forEach((out, i) => {
                const ratio = total ? weights[i] / total : 0;
                out.textContent = seconds(ratio * Number(val('target_sec')));
                bars[i].style.flexGrow = ratio;
                out.title = (ratio * 100).toFixed(1) + '%';
            });
        };
        find('[name=target_sec]').oninput = recalc;
        inputs.forEach(input => { input.oninput = recalc; });
        recalc();
    }

    function editor(item, source, hint = '') {
        const previous = !source;
        const action = previous ? `保存为第 ${item.revision + 1} 版` : '保存打法';
        const selectors = Object.entries(cues).map(([key, [label, choices]]) =>
            option(key, label, choices, item.direction?.[key])).join('');
        view(previous ? '编辑视频打法' : '存为视频打法',
            `<form class="vr-stack" id="vr-form">
                <div class="vr-name"><label>打法名称<input name="name" autocomplete="off" required maxlength="60"
                    placeholder="例如 科技产品测评" value="${esc(item.name || '')}"></label>${duration(item.target_sec, '目标秒数')}</div>
                <div class="vr-cues">${selectors}</div>
                ${segments(item, true)}
                ${styleInputs(item.video_style || defaults)}
                ${hint ? `<p>${esc(hint)}</p>` : ''}</form>`,
            `<p>${previous ? '已有作品保留原版本。' : '只保存表达和镜头安排，原稿、素材与路径留在原处。'}</p>`
                + button('back', '取消') + button('save', action, true));
        bindTiming(item);
        const form = find('form');
        find('[name=name]').focus();
        on('back', () => previous ? library('', item.id) : close());
        form.onsubmit = e => { e.preventDefault(); find('[data-do=save]').click(); };
        on('save', async () => {
            const name = val('name').trim();
            if (!name) throw new Error('请填写打法名称');
            const fields = [...form.querySelectorAll('[name=weight]')];
            const body = {
                ...source, work_version: item.work_version, name, target_sec: Number(val('target_sec')), video_style: chosenStyle(),
                direction: Object.fromEntries(Object.keys(cues).map(key => [key, val(key)])),
            };
            if (fields.some(el => el.value !== el.defaultValue)) body.weights = fields.map(el => Number(el.value));
            try {
                const saved = await write(previous ? libraryUrl + '/' + item.id : libraryUrl, body, previous ? 'PUT' : 'POST');
                await library('', saved.id);
            } catch (error) {
                if (source?.work_id && error.code === 'work_preview_changed' && !find('[data-do=reload]')) {
                    find('[data-do=back]').insertAdjacentHTML('beforebegin', button('reload', '重新读取分段'));
                    on('reload', async () => {
                        const fresh = await write(libraryUrl + '/preview', source);
                        find('.vr-timing').outerHTML = segments(fresh, true);
                        bindTiming(fresh);
                        item.work_version = fresh.work_version;
                        find('.vr-error').textContent = '';
                        find('[data-do=reload]').remove();
                        find('.vr-timing').scrollIntoView({block: 'nearest'});
                    }, true);
                }
                throw error;
            }
        }, true, form);
    }
    async function fromSource(source, ref) {
        const token = view('存为视频打法', '<p>正在读取镜头安排…</p>');
        try {
            const preview = await write(libraryUrl + '/preview', source);
            if (!visible(token)) return;
            let hint = '';
            if (source.reference) {
                if (!ref?.blueprint) ref = await api('/api/viral-ref/jobs/' + encodeURIComponent(source.reference.id));
                if (ref.blueprint_revision !== source.reference.revision) throw new Error('拆解已更新，请重新选择参考片');
                const key = ref.blueprint?.style?.preset;
                if (Object.hasOwn(presets, key)) {
                    preview.video_style = {...defaults, preset: key};
                    hint = `根据采样画面建议使用「${presets[key]}」，可自行更换。`;
                }
            } else {
                if (active()?.id !== source.work_id) throw new Error('已切换作品，请重新选择');
                preview.video_style = styleOf(active().job);
                preview.direction = materialPack(active().job).reference?.direction;
            }
            if (visible(token)) editor(preview, source, hint);
        } catch (error) {
            if (visible(token)) warn(error);
        }
    }

    async function library(query = '', selected = '') {
        const token = view('视频打法', '<p>正在读取打法…</p>');
        let items;
        try {
            items = (await api(libraryUrl)).items;
        } catch (error) {
            if (visible(token)) warn(error);
            return;
        }
        if (!visible(token)) return;
        if (!items.length) {
            view('视频打法', `<div class="vr-empty"><h3>还没有视频打法</h3>
                <p>从拆解或已编排的作品保存一套节奏和风格，下次输入 @打法 就能找到它。</p>
                ${button('ref', '选择拆解', true)} ${active()?.job.cutaway_editor?.length ? button('work', '从当前作品保存') : ''}
                </div>`);
            on('ref', () => { close(); return pickReference().catch(showError); });
            on('work', () => { close(); document.getElementById('recipe-save')?.click(); });
            return;
        }
        const work = active();
        const body = `<div class="vr-library"><aside>
            <input type="search" placeholder="搜索视频打法" aria-label="搜索视频打法" value="${esc(query)}">
            <div class="vr-list"></div></aside><section class="vr-detail"></section></div>`;
        view('视频打法', body);
        const search = find('[type=search]');
        const detail = find('.vr-detail');
        const list = find('.vr-list');
        const foot = find('footer');
        const tokenHere = revision;
        function display(item) {
            if (!visible(tokenHere)) return;
            find('.vr-error').textContent = '';
            list.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.id === item?.id)));
            if (!item) {
                detail.innerHTML = '<p class="vr-empty">没有匹配的打法</p>';
                foot.replaceChildren();
                return;
            }
            selected = item.id;
            const style = item.video_style || defaults;
            const speech = item.direction?.speed === 'auto' && item.speech?.units_per_sec
                ? ` · 参考语速约 ${Number(item.speech.units_per_sec)} 字/秒` : '';
            detail.innerHTML = `<div class="vr-row"><h3>${esc(item.name)} <small>第 ${Number(item.revision)} 版</small></h3>
                    ${duration(item.target_sec, '本次目标秒数')}</div>
                <div class="vr-intro">${swatch(style.preset)}
                    <div><strong>${summary(item)}</strong>
                    <p>${item.strategy === 'commentary' ? '同题独立解读' : '借结构换选题'} · ${item.pacing ? '按分段节奏' : '自由节奏'}${speech}</p>
                    <p>${presets[style.preset]} · ${style.caption === 'large' ? '大字幕' : '标准字幕'} · ${style.transition === 'soft' ? '柔和入场' : '跟随分镜'}</p>
                    </div></div>
                ${segments(item, false)}
                <div class="vr-tools">${button('edit', '编辑打法')}${button('review', '发布复盘')}${button('archive', '归档')}</div>`;
            const canBind = work?.job.status === 'active' && !work.pending;
            const canCreate = work?.job.entry_article_id;
            foot.innerHTML = `<p>${canCreate ? '另建会使用页头的' + (productionMode.value === 'digital_human_news' ? '数字人' : '普通快讯') + '模式。' : '从资讯库、热榜或链接选题。'}${canBind ? '绑定会替换参考和样式，保留口播。' : ''}</p>
                ${canBind ? button('attach', '绑定当前作品') : ''}
                ${button('stage', '选其他资讯', !canCreate)}
                ${canCreate ? button('new', '用当前资讯另建', true) : ''}`;
            detail.scrollTop = 0;
            bindTiming(item);
            const choice = () => {
                const target = Number(val('target_sec'));
                if (!Number.isInteger(target) || target < 10 || target > 180) throw new Error('目标时长请填写 10 到 180 秒之间的整数');
                return {recipe_id: item.id, target_sec: target};
            };
            on('stage', () => {
                const selected = choice();
                close();
                stageRecipe(item, selected.target_sec);
            });
            on('new', async () => {
                if (active()?.id !== work.id || !await ready(work.id)) throw new Error('请先确认当前作品的修改已保存');
                await chooseArticle(work.job.entry_article_id, {reference: choice()});
                close();
            }, true);
            on('attach', async () => {
                if (active()?.id !== work.id || !await changeReference('PUT', choice())) throw new Error('请先确认当前作品的修改已保存');
                close();
            }, true);
            on('edit', () => editor(item, null));
            on('review', () => openReview({recipe: item}));
            on('archive', () => {
                const tools = find('.vr-tools');
                tools.innerHTML = '<p>归档后从列表移除，已绑定的作品保留原版。</p>' + button('cancel', '取消') + button('confirm', '确认归档');
                on('cancel', () => display(item));
                on('confirm', async () => {
                    await api(libraryUrl + '/' + item.id, {method: 'DELETE'});
                    await library();
                }, true);
            });
        }
        function filter() {
            const term = search.value.trim().toLocaleLowerCase();
            const results = items.filter(item => item.name.toLocaleLowerCase().includes(term));
            list.innerHTML = results.map(item => `<button data-id="${esc(item.id)}" type="button">
                <strong>${esc(item.name)}</strong><small>第 ${Number(item.revision)} 版 · ${item.shots.length} 段 · ${Number(item.target_sec)} 秒</small></button>`).join('');
            list.querySelectorAll('button').forEach((b, index) => { b.onclick = () => display(results[index]); });
            display(results.find(item => item.id === selected) || results[0]);
        }
        search.oninput = filter;
        filter();
        if (!selected || items.length > 1) search.focus({preventScroll: true});
    }

    const metrics = {
        view_count: '播放', play_3s_rate: '3 秒播放率', completion_rate: '完播率', avg_watch_sec: '平均观看',
        like_count: '点赞', comment_count: '评论', share_count: '分享', favorite_count: '收藏',
        follow_count: '涨粉', profile_click_count: '主页点击',
    };
    const windows = {latest: '最近一次', '24h': '满 24 小时', '72h': '满 72 小时'};
    const platforms = {wechat_channels: '视频号', douyin: '抖音', kuaishou: '快手', xiaohongshu: '小红书', bilibili: '哔哩哔哩'};
    const statuses = {pending: '待发布', running: '发布中', publishing: '发布中', cancelled: '已取消',
        canceled: '已取消', failed: '发布失败', published: '已发布', skipped: '已跳过', draft: '草稿'};
    const account = row => esc(platforms[row.platform] || row.platform || '未知平台') + ' · ' + esc(row.nickname || '未命名账号');
    const edition = item => esc(item.name) + ' · 第 ' + Number(item.revision) + ' 版';
    function when(value) {
        return new Date(value).toLocaleString('zh-CN', {timeZone: 'Asia/Shanghai', hour12: false,
            year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'});
    }
    function metricGrid(values, counts) {
        return `<dl class="vr-metrics">${Object.entries(metrics).map(([key, label]) => {
            const unit = key.endsWith('rate') ? '%' : key === 'avg_watch_sec' ? ' 秒' : '';
            const value = values[key] == null ? '—' : Number(values[key]).toLocaleString('zh-CN', {maximumFractionDigits: 2}) + unit;
            return `<div><dt>${label}</dt><dd>${value}</dd>${counts ? `<small>${Number(counts[key])} 条</small>` : ''}</div>`;
        }).join('')}</dl>`;
    }
    function publication(row, horizon) {
        const details = row.recipe ? edition(row.recipe) :
            ({changed: '成片已更换，未归入打法', missing: '历史任务未记录打法', recorded: '未使用视频打法'})[row.attribution];
        const style = row.video_style;
        const info = [details, style ? presets[style.preset] : '', row.target_sec ? `目标 ${Number(row.target_sec)} 秒` : ''];
        const date = row.published_at || row.scheduled_at;
        let note = '';
        if (row.status === 'published') {
            if (row.recipe_conflict) note = '同一平台作品关联了不同打法版本，暂不计入中位数。请在发布中心核对。';
            else if (row.match === 'unmatched') note = '尚未匹配平台作品，请在发布中心核对。';
            else if (row.match === 'manual_matched') note = '已手动关联，请重新同步发布数据。';
            else if (!row.published_at && horizon !== 'latest') note = '未记录发布时间，无法判断观察窗口。';
            else if (!row.metrics) note = horizon === 'latest' ? '还没有可核实的同步记录，请重新同步。' : `还没有${windows[horizon]}的同步记录`;
            else if (row.match !== 'matched') note = '作品匹配待确认，本条暂不计入中位数。';
        }
        return `<article class="vr-result"><div class="vr-row"><strong>${esc(row.title)}</strong>
            <small>${esc(statuses[row.status] || row.status)}${date ? ' · ' + when(date) : ''}</small></div>
            <p>${account(row)} · ${info.filter(Boolean).join(' · ')}</p>
            ${row.metrics ? metricGrid(row.metrics) + `<p>采集于 ${when(row.metrics.fetched_at)}</p>` : ''}
            ${note ? `<p class="vr-callout">${note}</p>` : ''}</article>`;
    }
    function groupStats(group) {
        return `<article class="vr-result vr-benchmark"><div class="vr-row"><strong>${edition(group.recipe)}</strong>
            <small>${Number(group.sample_size)} 条样本</small></div><p>${account(group)} · 分项中位数</p>
            ${group.conflicting_posts ? `<p class="vr-callout">已排除 ${Number(group.conflicting_posts)} 条归属有冲突的作品。</p>` : ''}
            ${group.sample_size ? metricGrid(group.medians, group.counts) : '<p>该窗口还没有匹配确认的样本。</p>'}</article>`;
    }
    async function openReview(context, horizon = 'latest', accountId = '') {
        const {job, recipe} = context;
        const url = recipe ? libraryUrl + '/' + recipe.id : base + encodeURIComponent(job.id);
        const header = `<div class="vr-row"><div class="vr-windows">${Object.entries(windows)
            .map(([key, name]) => button(key, name, key === horizon)).join('')}</div>
            <div class="vr-filter"></div></div>`;
        const token = view(recipe ? '发布复盘 · ' + recipe.name : '发布复盘',
            `<div class="vr-stack">${header}<div class="vr-report" aria-live="polite">正在读取发布数据…</div></div>`,
            `<a href="/publish-queue">查看发布队列</a><a href="/publish-metrics">同步发布数据</a>
             ${button('refresh', '刷新')}${recipe ? button('back', '返回打法库') + button('edit', '调整下一版', true) : button('library', '查看打法库')}`);
        on('back', () => library('', recipe.id));
        on('edit', () => editor(recipe, null));
        on('library', () => library('', materialPack(job).reference?.recipe_id));
        on('refresh', () => openReview(context, horizon, accountId));
        Object.keys(windows).forEach(key => {
            find(`[data-do="${key}"]`).setAttribute('aria-pressed', String(key === horizon));
            on(key, () => openReview(context, key, accountId));
        });
        try {
            const data = await api(url + '/review?window=' + horizon);
            if (!visible(token)) return;
            const accounts = new Map(data.items.map(row => [row.account_id, account(row)]));
            if (!accounts.has(accountId)) accountId = '';
            const paintReport = () => {
                const matches = row => !accountId || row.account_id === accountId;
                const items = data.items.filter(matches);
                const groups = data.groups.filter(matches);
                const report = find('.vr-report');
                if (!items.length) {
                    report.innerHTML = '<div class="vr-empty"><h3>还没有关联的发布任务</h3><p>从自媒体 Agent 将成片加入发布队列后，可在这里查看进度与发布数据。</p></div>';
                    return;
                }
                const info = horizon === 'latest' ? '展示各条最近一次同步，采集时距可能不同。' :
                    `取发布${windows[horizon]}后的首条可用记录。`;
                const stats = groups.map(groupStats).join('');
                report.innerHTML = `<p>${info}时间为北京时间，— 表示平台未提供该项。中位数按同账号、同平台、同版本去重统计，仅供参考。</p>
                    ${recipe ? stats : ''}<h3>发布记录 · ${items.length}</h3>
                    ${items.map(row => publication(row, horizon)).join('')}${recipe ? '' : stats}`;
            };
            if (accounts.size > 1) {
                find('.vr-filter').innerHTML = `<select aria-label="筛选发布账号"><option value="">全部账号</option>${
                    [...accounts].map(([id, label]) => `<option value="${esc(id)}">${label}</option>`).join('')}</select>`;
                const select = find('.vr-filter select');
                select.value = accountId;
                select.onchange = () => { accountId = select.value; paintReport(); };
            }
            paintReport();
        } catch (error) {
            if (visible(token)) {
                find('.vr-report').replaceChildren();
                warn(error);
            }
        }
    }

    function actions(job, count) {
        const style = styleOf(job);
        const editable = ['active', 'ready', 'qa_failed'].includes(job.status);
        return `<div class="vr-actions">${editable ?
            `<button type="button" class="ma-btn" id="style-edit" title="视频样式"><i data-palette="${style.preset}"></i>样式 · ${presets[style.preset]}</button>` : ''}
            ${count ? '<button type="button" class="ma-btn" id="recipe-save">存为打法</button>' : ''}
            <button type="button" class="ma-btn" id="work-review">发布复盘</button></div>`;
    }
    function bind(job) {
        const work = active();
        function afterSave(action) {
            return async () => {
                if (await ready(job.id)) action(active().job);
            };
        }
        document.getElementById('style-edit')?.addEventListener('click', afterSave(editStyle));
        document.getElementById('recipe-save')?.addEventListener('click', afterSave(saved => fromSource({work_id: saved.id})));
        document.getElementById('work-review').onclick = () => openReview({job: work.job});
    }

    return {actions, bind, library, ready, summary, fromReference: (reference, job) => fromSource({reference}, job)};
};
