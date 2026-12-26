/* Only compare observed data within one account and time window. */
window.openRemakeComparison = async function ({modal, api, endpoint, esc, options, job}) {
    const url = endpoint + '/remake/compare';
    let data = await api(url), sequence = 0;
    const dialog = document.createElement('dialog');
    dialog.className = 'rm-dialog';
    dialog.id = 'rm-compare';
    dialog.setAttribute('aria-label', '版本对比');
    modal.append(dialog);
    const $ = selector => dialog.querySelector(selector);
    const format = (n, unit = '') => n == null ? '—' : Number(n).toLocaleString('zh-CN', {maximumFractionDigits:2}) + unit;
    const when = value => value ? new Date(value).toLocaleString('zh-CN', {hour12:false}) : '—';
    const platforms = {wechat_channels:'视频号', douyin:'抖音', kuaishou:'快手', xiaohongshu:'小红书', bilibili:'哔哩哔哩'};
    const accounts = Object.fromEntries(data.groups.map(g => [g.account_id,
        (platforms[g.platform] || g.platform) + ' · ' + (g.nickname || '未命名账号')]));
    const label = s => [({classic:'经典',signal:'蓝调科技',paper:'浅色专栏',ember:'暖色聚焦'})[s.preset],
        s.caption === 'large' ? '大字幕' : '标准字幕', s.transition === 'soft' ? '柔和入场' : '直接切换'].join(' · ');
    const rows = [
        ['成片 / 目标', r => format(r.duration_sec, ' 秒') + ' / ' + format(r.target_sec, ' 秒')],
        ['段落结构', r => r.roles.join(' → ')],
        ['增减', r => `扩充 ${r.expanded} 段 · 跳过 ${r.skipped} 镜`],
        ['口播风格', r => [r.personal_style && r.personal_style.name + ' · 第 ' + r.personal_style.revision + ' 版',
            r.has_playbook && '口播打法', r.has_preference && '长期偏好'].filter(Boolean).join(' / ') || '本片自定'],
        ['画面样式', r => label(r.style)],
        ['主播出镜', r => format(100*r.on_camera_ratio, '%')],
        ['直接取用', r => `原片视频 ${r.direct_use.video} 段 · 静帧 ${r.direct_use.image} 张 · 原句 ${r.direct_use.script} 句`],
        ['替换素材', r => [...r.replacements, r.gallery_count ? `图库 ${r.gallery_count} 张` : ''].filter(Boolean).join('、') || '无'],
    ];
    const metrics = {view_count:'播放',completion_rate:'完播率',play_3s_rate:'3 秒播放率',avg_watch_sec:'平均观看',
        like_count:'点赞',comment_count:'评论',share_count:'分享',favorite_count:'收藏',follow_count:'涨粉',profile_click_count:'主页点击'};
    dialog.innerHTML = `<div class="rm-row"><h2>同原片版本对比</h2><button id="rc-close">返回分镜</button></div>
        <div class="rm-row"><label>比较范围<select id="rc-account"><option value="">本机成片</option>${options(accounts)}</select></label>
            <label>观察窗口<select id="rc-window">${options({latest:'最近一次','24h':'满 24 小时','72h':'满 72 小时'})}</select></label>
            <small id="rc-count"></small></div>
        <p id="rc-note" role="status"></p>
        <div id="rc-table" tabindex="0" aria-label="各版本对照表"></div>`;
    function draw() {
        const account = $('#rc-account').value;
        const group = data.groups.find(g => g.account_id === account);
        const items = [...(account ? group?.items || [] : data.local)];
        items.sort((a,b) => Number(b.work_id === job.id) - Number(a.work_id === job.id));
        $('#rc-count').textContent = `共 ${items.length} 条`;
        $('#rc-window').disabled = !account;
        $('#rc-note').textContent = account
            ? '只显示精确匹配的同步数据。满 24 或 72 小时取到达该时长后的首次记录。横线表示暂无数据。'
            : '对比同一原片已完成的版本。选定账号可查看对应的已发布版本和表现。';
        const fields = [...rows];
        if (account) {
            fields.unshift(['发布时间', r => when(r.published_at)], ['数据采集', r => r.note || when(r.metrics?.fetched_at)],
                ...Object.entries(metrics).filter(([key]) => ['view_count','completion_rate'].includes(key) ||
                    items.some(r => r.metrics?.[key] != null)).map(([key, title]) => [title, r => format(r.metrics?.[key],
                    key.endsWith('rate') ? '%' : key === 'avg_watch_sec' ? ' 秒' : '')]));
        }
        $('#rc-table').innerHTML = items.length ? `<table><thead><tr><th scope="col">项目</th>${items.map(r =>
            `<th scope="col">${esc(r.title)}<br><small>${r.work_id === job.id ? '当前作品 · ' : ''}稿件第 ${r.version} 版 · 拆解第 ${r.source_revision} 版</small></th>`).join('')}</tr></thead>
            <tbody>${fields.map(([title, value]) => `<tr><th scope="row">${title}</th>${items.map(r =>
                `<td>${esc(value(r))}</td>`).join('')}</tr>`).join('')}</tbody></table>` : '<p>当前范围暂无可比较的版本。</p>';
        $('#rc-table').scrollTo(0,0);
    }
    $('#rc-account').onchange = draw;
    $('#rc-window').onchange = async () => {
        const id = ++sequence;
        $('#rc-table').hidden = true;
        $('#rc-note').textContent = '读取已同步数据…';
        try {
            const next = await api(url + '?window=' + encodeURIComponent($('#rc-window').value));
            if (id !== sequence || !dialog.open) return;
            data = next;
            draw();
        } catch (e) {
            if (id !== sequence || !dialog.open) return;
            $('#rc-window').value = data.window;
            draw();
            $('#rc-note').textContent = e.message;
        } finally {
            if (id === sequence) $('#rc-table').hidden = false;
        }
    };
    dialog.onclick = event => {
        event.stopPropagation();
        if (event.target.id === 'rc-close') dialog.close();
    };
    dialog.oncancel = event => event.stopPropagation();
    dialog.onclose = () => dialog.remove();
    draw();
    dialog.showModal();
};
