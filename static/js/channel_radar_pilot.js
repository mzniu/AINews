(function () {
    'use strict';
    const $ = (id) => document.getElementById(id);
    const state = { settings: null, providers: [], targets: [], runs: [], keystream: null, activePanel: 'overview', shellActive: true, pollTimer: null, statusTimer: null };
    const PROVIDERS = { anydata: 'AnyData', tikhub: 'TikHub' };
    const STATUSES = { pending: '排队中', running: '运行中', succeeded: '完成', failed: '失败', budget_blocked: '限额阻止', cancelled: '已取消' };
    const KINDS = { account: '账号跟踪', keyword: '关键词搜索', account_resolve: '账号查询', video_detail: '单条作品详情' };
    KINDS.video_download = '单条视频下载';
    const METRICS = { likes: '点赞', comments: '评论', shares: '转发', favorites: '收藏', views: '播放量' };

    function esc(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
            return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
        });
    }
    function time(value) {
        if (!value) return '—';
        if (window.formatBeijingDateTime) return window.formatBeijingDateTime(value, { second: false });
        var d = new Date(value);
        return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' });
    }
    function money(value) { return value == null || value === '' ? '待确认' : '$' + Number(value).toFixed(3); }
    function status(text, tone) { return '<span class="radar-state ' + esc(tone || '') + '">' + esc(text) + '</span>'; }
    function toast(message, error) {
        var bar = $('statusBar');
        clearTimeout(state.statusTimer);
        bar.textContent = message || '';
        bar.className = 'channel-radar-live-status' + (message ? ' show' : '') + (error ? ' error' : '');
        if (message) state.statusTimer = setTimeout(function () { bar.className = 'channel-radar-live-status'; }, 3600);
    }
    function pageMessage(message) { $('pageStatus').textContent = message || ''; }
    function errorText(error, fallback) {
        if (error && typeof error.message === 'string' && error.message) return error.message;
        if (typeof error === 'string' && error) return error;
        try {
            var text = String(error);
            if (text && text !== '[object Object]' && text !== 'undefined') return text;
        } catch (ignored) {}
        return fallback || '未知错误';
    }
    async function api(path, options) {
        var response = await fetch(path, options);
        var data = await response.json().catch(function () { return {}; });
        if (!response.ok) throw new Error(data.detail || data.message || ('HTTP ' + response.status));
        return data;
    }
    function json(method, data) {
        return { method: method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) };
    }
    function statusFor(provider) {
        if (!state.settings || !state.settings.enabled) return ['试点未启用', 'warn'];
        if (!provider.enabled) return ['来源未启用', 'warn'];
        if (!provider.credential_configured) return ['凭据未配置', 'bad'];
        if (provider.estimated_unit_cost_usd == null) return ['费用待设置', 'warn'];
        return ['可采样', 'good'];
    }
    function renderOverview() {
        var enabled = state.targets.filter(function (t) { return t.enabled; });
        var accounts = enabled.filter(function (t) { return t.kind === 'account'; }).length;
        var keywords = enabled.filter(function (t) { return t.kind === 'keyword'; }).length;
        var ready = state.providers.filter(function (p) { return p.ready; }).length;
        var latest = state.runs.find(function (r) { return r.status === 'succeeded'; });
        var spent = state.providers.reduce(function (n, p) { return n + Number(p.today_spend_reserved_usd || 0); }, 0);
        var caps = state.providers.reduce(function (n, p) { return n + Number(p.max_daily_spend_usd || 0); }, 0);
        var stats = [
            ['可采样来源', ready + '/' + state.providers.length, '凭据、来源开关和单次费用均已配置'],
            ['账号目标', String(accounts), '已启用的账号跟踪目标'],
            ['关键词目标', String(keywords), '已启用的赛道搜索目标'],
            ['今日费用', money(spent) + ' / ' + money(caps), latest ? '最近成功 ' + time(latest.finished_at) : '包括未知费用的预留估算']
        ];
        $('overviewStats').innerHTML = stats.map(function (row) {
            return '<article class="channel-radar-stat-card"><span class="channel-radar-stat-label">' + esc(row[0]) +
                '</span><strong class="channel-radar-stat-value">' + esc(row[1]) +
                '</strong><span class="channel-radar-stat-note">' + esc(row[2]) + '</span></article>';
        }).join('');
        pageMessage(state.settings && state.settings.enabled
            ? '试点已启用。只有明确启用的来源和目标会进入采样队列。'
            : '试点当前关闭。配置 API 凭据、调用上限和费用估算后，可在“试点设置”中启用。');

        $('providerCards').innerHTML = state.providers.length ? state.providers.map(function (p) {
            var label = statusFor(p);
            var caps = (p.capabilities || []).map(function (c) {
                return ({ account_search: '账号搜索', account_videos: '账号作品', keyword_search: '关键词搜索', channel_id_resolution: '账号标识解析' })[c] || c;
            }).join('、');
            return '<article class="provider-card"><div class="provider-card-head"><h3 class="provider-card-name">' + esc(p.name) +
                '</h3>' + status(label[0], label[1]) + '</div><div class="provider-card-details">' +
                '<div class="provider-card-detail">能力声明<strong>' + esc(caps || '待验证') + '</strong></div>' +
                '<div class="provider-card-detail">最近成功<strong>' + esc(time(p.last_success_at)) + '</strong></div>' +
                '<div class="provider-card-detail">今日调用<strong>' + Number(p.today_calls || 0) + ' / ' + Number(p.max_daily_calls || 0) + '</strong></div>' +
                '<div class="provider-card-detail">费用预留<strong>' + esc(money(p.today_spend_reserved_usd)) + ' / ' + esc(money(p.max_daily_spend_usd)) + '</strong></div>' +
                '</div></article>';
        }).join('') : '<p class="text-muted small">尚未配置数据来源。</p>';

        $('recentRunList').innerHTML = state.runs.length ? state.runs.slice(0, 7).map(function (r) {
            var tone = r.status === 'succeeded' ? 'good' : (r.status === 'failed' || r.status === 'budget_blocked' ? 'bad' : 'warn');
            return '<div class="recent-run-item"><div><div class="recent-run-title">' + esc(r.target_label || KINDS[r.kind] || '采样任务') +
                '</div><div class="recent-run-meta">' + esc(PROVIDERS[r.provider_id] || r.provider_id) + ' · ' +
                esc(time(r.started_at || r.created_at)) + ' · ' + Number(r.result_count || 0) + ' 条</div></div>' +
                status(STATUSES[r.status] || r.status, tone) + '</div>';
        }).join('') : '<p class="text-muted small">还没有采样记录。添加目标并执行一次手动采样即可开始。</p>';
        loadRecentObservations().catch(function () {});
    }
    async function loadRecentObservations() {
        var data = await api('/api/channel-radar/pilot/observations?review_status=unreviewed&limit=5');
        if (!data.items || !data.items.length) {
            $('recentObservationList').innerHTML = '<p class="text-muted small">采样完成后，待复核作品会显示在这里。</p>';
            return;
        }
        $('recentObservationList').innerHTML = data.items.map(function (item) {
            return '<article class="channel-radar-observation-card"><div class="observation-card-head"><div>' +
                '<h3 class="observation-title">' + esc(item.title || '标题未提供') + '</h3><div class="observation-meta">' +
                '<span>' + esc(item.target_label || '目标已删除') + '</span><span>' + esc(PROVIDERS[item.provider_id] || item.provider_id) +
                '</span><span>观测 ' + esc(time(item.observed_at)) + '</span></div></div>' + status('待复核', 'warn') + '</div></article>';
        }).join('');
    }
    function renderProviderFilter() {
        var current = $('reviewProviderFilter').value;
        $('reviewProviderFilter').innerHTML = '<option value="">所有来源</option>' + state.providers.map(function (p) {
            return '<option value="' + esc(p.id) + '">' + esc(p.name) + '</option>';
        }).join('');
        if (state.providers.some(function (p) { return p.id === current; })) $('reviewProviderFilter').value = current;
    }
    function renderReviewTargetFilter() {
        var select = $('reviewTargetFilter');
        if (!select) return;
        var current = select.value;
        select.innerHTML = '<option value="">所有目标</option>' + state.targets.map(function (target) {
            return '<option value="' + esc(target.id) + '">' +
                esc((KINDS[target.kind] || target.kind) + ' · ' + target.label) + '</option>';
        }).join('');
        if (state.targets.some(target => target.id === current)) select.value = current;
    }
    function renderTargets() {
        var kind = $('targetKindFilter').value;
        var enabled = $('targetStateFilter').value;
        var targets = state.targets.filter(function (t) {
            if (kind && t.kind !== kind) return false;
            if (enabled === 'enabled' && !t.enabled) return false;
            if (enabled === 'disabled' && t.enabled) return false;
            return true;
        });
        $('targetCountHint').textContent = state.targets.length + ' 个目标，最多 ' + (state.maxTargets || 15) + ' 个';
        if (!targets.length) {
            $('targetTableBody').innerHTML = '<tr><td colspan="6" class="empty-cell">还没有符合条件的目标。点击“添加目标”开始配置。</td></tr>';
            return;
        }
        $('targetTableBody').innerHTML = targets.map(function (t) {
            var refs = Object.entries(t.provider_refs || {}).map(function (entry) {
                return (PROVIDERS[entry[0]] || entry[0]) + ' · ' + entry[1];
            }).join('，');
            var latest = t.latest_run;
            var targetNote = t.kind === 'keyword' ? t.normalized_value : '';
            if (t.kind === 'keyword' && t.config && t.config.synonyms && t.config.synonyms.length) targetNote += ' · 同义词 ' + t.config.synonyms.join('、');
            return '<tr><td>' + esc(KINDS[t.kind] || t.kind) + '</td><td><strong>' + esc(t.label) + '</strong>' +
                '<div class="small text-muted">' + esc(targetNote) + '</div></td>' +
                '<td class="small">' + esc(refs || (t.kind === 'keyword' ? '使用所有已启用来源' : '未配置来源标识')) + '</td>' +
                '<td class="small">' + (latest ? esc(STATUSES[latest.status] || latest.status) + ' · ' + esc(time(latest.finished_at || latest.created_at)) : '尚未运行') +
                '</td><td>' + status(t.enabled ? '已启用' : '已暂停', t.enabled ? 'good' : 'warn') + '</td>' +
                '<td><div class="radar-row-actions"><button class="btn btn-soft btn-sm" data-target-probe="' + esc(t.id) + '" type="button">采样</button>' +
                '<button class="btn btn-soft btn-sm" data-target-toggle="' + esc(t.id) + '" data-enabled="' + (t.enabled ? '1' : '0') + '" type="button">' +
                (t.enabled ? '暂停' : '启用') + '</button><button class="btn btn-soft btn-sm" data-target-delete="' + esc(t.id) + '" type="button">删除</button></div></td></tr>';
        }).join('');
    }
    function renderRuns() {
        if (!state.runs.length) {
            $('runTableBody').innerHTML = '<tr><td colspan="9" class="empty-cell">尚无运行记录。</td></tr>';
            return;
        }
        $('runTableBody').innerHTML = state.runs.map(function (r) {
            var tone = r.status === 'succeeded' ? 'good' : (r.status === 'failed' || r.status === 'budget_blocked' ? 'bad' : 'warn');
            var fee = r.charge_state === 'actual' ? money(r.billed_amount) + ' 实际' : money(r.billed_amount) + (r.charge_state === 'unconfirmed' ? ' 预留' : ' 估算');
            var searchInfo = r.search_expression ? '<div class="small text-muted">搜索词：' + esc(r.search_expression) +
                (Number(r.expression_count || 0) > 1 ? '（同义词 ' + (Number(r.expression_index || 0) + 1) + '/' + Number(r.expression_count) + '）' : '') +
                '</div>' : '';
            var sortInfo = r.sort_mode === 'hot' ? '<div class="small text-muted">TikHub 热度排序：点赞降序</div>' :
                (r.sort_mode === 'likes_desc_returned_page' ? '<div class="small text-muted">账号作品：本页按点赞降序</div>' : '');
            var runAction = r.kind === 'video_download' && r.download_url
                ? '<button class="btn btn-soft btn-sm" data-download-run="' + esc(r.download_url) + '" data-download-filename="' + esc(r.download_filename || '') + '" type="button">再次下载</button>'
                : (r.kind === 'video_download' && r.status === 'succeeded' && r.observation_id
                    ? '<button class="btn btn-soft btn-sm" data-redownload-observation="' + esc(r.observation_id) + '" type="button" title="缓存已过期或被清理，重新下载会调用一次 TikHub 详情（计费）">重新下载</button>'
                    : ((r.status === 'failed' || r.status === 'budget_blocked')
                        ? '<button class="btn btn-soft btn-sm" data-retry-run="' + esc(r.id) + '" type="button">重试</button>' : '—'));
            return '<tr><td>' + status(STATUSES[r.status] || r.status, tone) + '</td><td>' + esc(r.target_label || KINDS[r.kind] || '账号查询') +
                searchInfo + sortInfo +
                '</td><td>' + esc(PROVIDERS[r.provider_id] || r.provider_id) + '</td><td>' + Number(r.result_count || 0) +
                '</td><td>' + (r.latency_ms == null ? '—' : Number(r.latency_ms) + ' ms') + '</td><td>' + esc(fee) +
                '</td><td class="small">' + esc(time(r.started_at || r.created_at)) + '</td><td class="small">' + esc(r.error_message || '—') + '</td>' +
                '<td>' + runAction + '</td></tr>';
        }).join('');
    }
    const labelOptions = {
        account_match: ['账号身份', { matched: '匹配', not_matched: '不匹配', uncertain: '无法判断' }],
        relevance: ['关键词相关性', { relevant: '相关', irrelevant: '不相关', uncertain: '无法判断' }],
        candidate_viral: ['候选热度', { above_baseline: '达到账号基线', below_baseline: '未达到', insufficient_evidence: '证据不足' }]
    };
    const reviews = { review: { page: 1 }, fetched: { page: 1 } };
    const drafts = new Map();
    const fetching = new Set();
    let reviewRequest = 0;
    let searchTimer;

    function renderLabels(item) {
        const labels = item.labels || {};
        const draft = drafts.get(item.id);
        const reason = draft ? draft.reason : (Object.values(labels).find(label => label.reason)?.reason || '');
        return '<div class="observation-labels">' + Object.entries(labelOptions).map(([type, [title, options]]) => {
            const current = draft ? draft[type] : labels[type]?.value;
            return '<label><span class="field-label">' + title + '</span><select class="form-control" data-label-type="' + type + '">' +
                '<option value="">未标注</option>' + Object.entries(options).map(([value, text]) =>
                    '<option value="' + value + '"' + (value === current ? ' selected' : '') + '>' + text + '</option>'
                ).join('') + '</select></label>';
        }).join('') +
            '<label><span class="field-label">复核说明</span><input class="form-control" data-label-reason type="text" maxlength="500" value="' +
            esc(reason) + '" placeholder="选填"></label><button class="btn btn-primary btn-sm" data-save-labels="' + esc(item.id) + '" type="button">保存标注</button></div>';
    }

    function detailButton(item, price) {
        const busy = fetching.has(item.id);
        return '<button class="btn btn-soft btn-sm" data-fetch-detail="' + esc(item.id) + '" type="button"' +
            (busy ? ' disabled' : '') + '>' +
            (busy ? '获取中…' : (item.detail_fetched_at ? '刷新详情' : '获取详情') + ' · 约 ' + price) + '</button>';
    }

    function workTitle(item) {
        return item.short_title || item.title || '标题未提供';
    }

    function workCopy(item) {
        const seen = new Set([workTitle(item)]);
        const lines = [];
        for (const [label, value] of [['作品摘要', item.summary], ['作品简介', item.description], ['原文', item.title]]) {
            if (!value || seen.has(value)) continue;
            seen.add(value);
            lines.push('<div><strong>' + label + '</strong><p>' + esc(value) + '</p></div>');
        }
        if (item.tags?.length) {
            lines.push('<div class="review-topics" aria-label="作品话题">' +
                item.tags.map(tag => '<span>#' + esc(tag) + '</span>').join('') + '</div>');
        }
        return lines.length ? '<div class="review-copy">' + lines.join('') + '</div>' : '';
    }

    function videoPreview(item) {
        const file = item.download;
        if (!file) return '';
        const available = !!file.download_url;
        return '<div class="review-preview">' +
            '<video controls playsinline preload="none" aria-label="已下载视频" ' +
            (available ? 'data-src="' + esc(file.download_url + '?preview=1') + '"' : 'hidden') + '></video>' +
            '<div class="review-preview-info">' +
            (item.reference_id
                ? '<a class="btn btn-soft btn-sm" href="/media-agent?remake=' + encodeURIComponent(item.reference_id) + '">复刻原片</a>'
                : available ? '<button type="button" class="btn btn-soft btn-sm" data-remake data-reference="' + esc(item.id) + '">复刻原片</button>'
                    : '<a class="text-button" href="/media-agent?remake=local">导入本地视频复刻</a>') +
            (item.reference_id
                ? '<a class="btn btn-soft btn-sm" href="/viral-ref?job=' + encodeURIComponent(item.reference_id) + '">查看拆解</a>'
                : available ? '<button type="button" class="btn btn-soft btn-sm" data-reference="' + esc(item.id) + '">拆解并创作</button>'
                    : '<a class="text-button" href="/viral-ref">从本地视频拆解</a>') +
            (available ? '<span>本地视频 · ' + formatBytes(file.file_size) + '</span>' +
                '<button type="button" class="text-button" data-save-cached="' + esc(file.download_url) +
                '" data-filename="' + esc(file.filename) + '">再次保存</button>' : '') +
            '</div><div class="review-preview-fallback"' + (available ? ' hidden' : '') + '>' +
            '<span role="status">缓存已过期或清理，可直接打开已保存的 MP4。</span> ' +
            '<button type="button" class="text-button" data-pick-video>选择本地视频</button>' +
            '<input type="file" hidden accept="video/mp4,.mp4" data-local-video>' +
            '</div></div>';
    }

    function pausePreviews(except) {
        $('observationList').querySelectorAll('video').forEach(video => {
            if (video !== except && !video.paused) video.pause();
        });
    }

    function releasePreviews() {
        pausePreviews();
        $('observationList').querySelectorAll('video[src^="blob:"]').forEach(video => URL.revokeObjectURL(video.src));
    }

    function bindPreviews() {
        const list = $('observationList');
        list.addEventListener('toggle', event => {
            const row = event.target;
            if (!row.matches('.review-row')) return;
            const video = row.querySelector('video');
            if (!video) return;
            if (!row.open) video.pause();
            else if (video.dataset.src && !video.src) {
                video.preload = 'metadata';
                video.src = video.dataset.src;
            }
        }, true);
        list.addEventListener('play', event => pausePreviews(event.target), true);
        list.addEventListener('error', event => {
            const video = event.target;
            if (!video.matches('.review-preview video')) return;
            const area = video.closest('.review-preview');
            video.hidden = true;
            area.querySelector('[data-save-cached]')?.remove();
            const fallback = area.querySelector('.review-preview-fallback');
            fallback.hidden = false;
            fallback.querySelector('span').textContent = '无法播放，请刷新列表或选择本地 MP4。';
        }, true);
        list.addEventListener('change', event => {
            const input = event.target;
            if (!input.matches('[data-local-video]') || !input.files.length) return;
            const area = input.closest('.review-preview');
            const video = area.querySelector('video');
            if (video.src.startsWith('blob:')) URL.revokeObjectURL(video.src);
            const file = input.files[0];
            video.src = URL.createObjectURL(file);
            video.preload = 'metadata';
            video.hidden = false;
            area.querySelector('.review-preview-fallback span').textContent = file.name + ' · ' + formatBytes(file.size);
            input.value = '';
        });
        list.addEventListener('click', async event => {
            const reference = event.target.closest('[data-reference]');
            if (reference) {
                const remake = reference.hasAttribute('data-remake');
                reference.disabled = true;
                reference.textContent = '正在加入参考库…';
                try {
                    const job = await api('/api/viral-ref/radar/' + encodeURIComponent(reference.dataset.reference), {method: 'POST'});
                    const link = document.createElement('a');
                    link.className = reference.className;
                    link.href = (remake ? '/media-agent?remake=' : '/viral-ref?job=') + encodeURIComponent(job.id);
                    link.textContent = remake ? '复刻原片' : '查看拆解';
                    reference.replaceWith(link);
                    pausePreviews();
                    link.click();
                } catch (error) {
                    toast(errorText(error), true);
                    reference.disabled = false;
                    reference.textContent = remake ? '复刻原片' : '拆解并创作';
                }
                return;
            }
            const pick = event.target.closest('[data-pick-video]');
            if (pick) return pick.nextElementSibling.click();
            const save = event.target.closest('[data-save-cached]');
            if (!save) return;
            save.disabled = true;
            try {
                await saveVideoToDownloads({ download_url: save.dataset.saveCached, filename: save.dataset.filename });
            } catch (error) {
                toast(errorText(error) + '，请刷新列表后重试', true);
            } finally {
                save.disabled = false;
            }
        });
    }

    function observationDetails(item, price, quickFetch) {
        const baseline = item.baseline;
        const missing = Object.entries(item.field_availability || {}).filter(([, field]) => field?.state === 'missing');
        const fields = { ...METRICS, title: '标题', published_at: '发布时间', platform_account_id: '账号 ID', platform_video_id: '作品 ID', account_name: '账号', canonical_url: '作品链接' };
        const excluded = item.filter_flags?.excluded_terms_hit || [];
        const notes = [
            '发布 ' + time(item.published_at), '观测 ' + time(item.observed_at),
            item.detail_fetched_at && '获取详情 ' + time(item.detail_fetched_at),
            item.platform_video_id && '作品 ID ' + item.platform_video_id,
            item.platform_account_id && '账号 ID ' + item.platform_account_id
        ].filter(Boolean);
        let actions = '';
        if (item.provider_id === 'tikhub') {
            if (item.can_fetch_detail && !quickFetch) actions += detailButton(item, price);
            if (!item.download?.download_url) {
                actions += item.can_fetch_detail
                    ? '<button class="btn btn-soft btn-sm" data-download-video="' + esc(item.id) + '" type="button">下载视频 · 约 ' + price + '</button>' +
                      '<span class="small text-muted">下载会调用一次 TikHub 详情（计费），缓存有效期内重下免费</span>'
                    : '<span class="small text-muted">缺少详情引用，重新搜索后才能获取详情或下载视频。</span>';
            }
        }
        return '<div class="review-detail"><div class="review-content">' + videoPreview(item) +
            '<div class="review-info">' + workCopy(item) +
            '<div class="observation-meta">' + notes.map(note => '<span>' + esc(note) + '</span>').join('') +
            (item.canonical_url ? '<a class="text-button" href="' + esc(item.canonical_url) + '" target="_blank" rel="noopener noreferrer">平台作品页 ↗</a>' : '') + '</div>' +
            (baseline ? '<div class="observation-field-note">微信客户端基准 · ' + Object.entries(baseline.metrics || {}).map(([key, value]) =>
                esc(METRICS[key] || key) + ' ' + (value == null ? '未记录' : Number(value).toLocaleString('zh-CN'))).join(' · ') + '</div>' : '') +
            (excluded.length ? '<div class="observation-field-note">命中排除词 · ' + esc(excluded.join('、')) + '</div>' : '') +
            (missing.length ? '<div class="observation-field-note">未提供字段 · ' + missing.map(([key, field]) =>
                esc(fields[key] || key) + (field.reason && field.reason !== 'not_returned' ? '（' + esc(field.reason) + '）' : '')).join('、') + '</div>' : '') +
            (actions ? '<div class="observation-detail-actions">' + actions + '</div>' : '') + '</div></div>' + renderLabels(item) + '</div>';
    }

    function observationRow(item, open) {
        const reviewed = Object.keys(item.labels || {}).length > 0;
        const fetched = item.detail_fetched_at;
        const meta = [item.account_name, item.target_label, PROVIDERS[item.provider_id] || item.provider_id,
            state.activePanel === 'fetched' ? '获取 ' + time(fetched) : '观测 ' + time(item.observed_at)];
        const cover = item.cover_url
            ? '<img class="observation-cover" src="' + esc(item.cover_url) + '" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.hidden=true">'
            : '';
        const price = money(state.providers.find(p => p.id === 'tikhub')?.estimated_unit_cost_usd || 0.01);
        const hasMetrics = Object.keys(METRICS).some(key => item.metrics?.[key] != null);
        const quickFetch = !hasMetrics && !fetched && item.can_fetch_detail;
        const metrics = hasMetrics ? Object.entries(METRICS).map(([key, title]) => {
            const value = item.metrics?.[key];
            return '<span class="review-number"><span>' + title + '</span><b>' +
                (value == null ? '—' : Number(value).toLocaleString('zh-CN')) + '</b></span>';
        }).join('') : '<span class="review-no-metrics">' + (quickFetch ? detailButton(item, price) : '暂无互动数据') + '</span>';
        return '<details class="review-row" data-observation-id="' + esc(item.id) + '"' + (open ? ' open' : '') + '>' +
            '<summary>' +
                '<span class="review-work">' + cover + '<span class="observation-heading">' +
                    '<span class="observation-title" title="' + esc(item.title) + '">' + esc(workTitle(item)) + '</span>' +
                    '<span class="observation-meta">' + meta.filter(Boolean).map(text => '<span>' + esc(text) + '</span>').join('') + '</span>' +
                '</span></span>' +
                '<span class="review-metrics">' + metrics + '</span>' +
                '<span class="review-status">' + status(reviewed ? '已复核' : '待复核', reviewed ? 'good' : 'warn') +
                (item.download?.download_url ? '<span>已下载</span>' : '') +
                (state.activePanel === 'fetched' || quickFetch ? '' : '<span>' + (fetched ? '已获取详情' : item.can_fetch_detail ? '可获取详情' : '暂不可获取') + '</span>') +
                '</span><span class="review-toggle"><span>' + (reviewed ? '查看' : '复核') + '</span></span>' +
            '</summary>' + observationDetails(item, price, quickFetch) + '</details>';
    }

    function renderObservations(items) {
        releasePreviews();
        const list = $('observationList');
        if (!items.length) {
            list.innerHTML = '<div class="empty-cell">' + (state.activePanel === 'fetched'
                ? '没有符合条件的已获取作品。可在“结果复核”中展开作品并获取详情。'
                : '没有符合条件的作品。请调整筛选条件，或在“监控目标”中执行采样。') + '</div>';
            return;
        }
        const open = new Set(Array.from(list.querySelectorAll('details[open]'), row => row.dataset.observationId));
        const groups = new Map();
        for (const item of items) {
            const key = item.target_id && item.platform_video_id ? item.target_id + ':' + item.platform_video_id : item.id;
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(item);
        }
        const sort = $('reviewFilters').elements.sort.value;
        const header = '<div class="review-columns"><span>作品与来源</span><span class="review-metrics">' +
            Object.entries(METRICS).map(([key, title]) =>
                '<button type="button" data-sort-metric="' + key + '" aria-pressed="' + (key === sort) +
                '" title="按' + title + '从高到低排序">' + title + (key === sort ? ' ↓' : '') + '</button>'
            ).join('') + '</span><span>状态</span><span>操作</span></div>';
        list.innerHTML = header + Array.from(groups.values(), group => {
            const rows = group.map(item => observationRow(item, open.has(item.id))).join('');
            return group.length === 1 ? rows : '<section class="review-comparison"><strong>同一作品 · ' + group.length + ' 个来源对照</strong>' + rows + '</section>';
        }).join('');
    }
    function showAdvanced(show) {
        $('reviewAdvanced').hidden = !show;
        $('toggleReviewFilters').setAttribute('aria-expanded', String(show));
        $('toggleReviewFilters').textContent = show ? '收起筛选' : '更多筛选';
    }

    function openReview(reset = false) {
        releasePreviews();
        const view = reviews[state.activePanel];
        const fetched = state.activePanel === 'fetched';
        const form = $('reviewFilters');
        if (reset) {
            view.page = 1;
            view.filters = null;
            view.advanced = false;
        }
        $('reviewTitle').textContent = fetched ? '已获取数据' : '结果复核';
        $('reviewHint').textContent = fetched
            ? '已成功获取详情的作品，包含待复核和已复核记录。展开可查看详情或继续标注。'
            : '展开作品可标注、获取详情或下载。每个来源显示最近一次匹配记录，缺失指标显示为“—”。';
        $('reviewDetailFilter').hidden = fetched;
        $('reviewBaselines').hidden = fetched;
        $('addBaselineBtn').hidden = fetched;
        form.reset();
        const filters = view.filters || (fetched ? { detail_status: 'fetched', sort: 'fetched' } : { review_status: 'unreviewed' });
        for (const [name, value] of Object.entries(filters)) {
            const control = form.elements[name];
            control.value = value;
            if (control.tagName === 'SELECT' && control.selectedIndex < 0) control.selectedIndex = 0;
        }
        showAdvanced(!!view.advanced);
        $('observationList').replaceChildren();
        $('reviewPages').hidden = true;
        loadObservations();
    }

    function summarizeFilters(form) {
        const f = form.elements;
        const selected = field => field.selectedOptions[0]?.textContent;
        const conditions = [f.kind, f.target_id, f.provider_id, f.label].filter(field => field.value).map(selected);
        if (f.start.value || f.end.value) conditions.push(selected(f.date_field) + ' ' + (f.start.value || '不限') + ' 至 ' + (f.end.value || '不限'));
        if (f.minimum.value) conditions.push(selected(f.metric) + ' ≥ ' + f.minimum.value);
        $('reviewConditions').textContent = conditions.join(' · ');
    }

    async function loadObservations(quiet = false) {
        const view = reviews[state.activePanel];
        if (!view) return;
        const interacting = () => $('observationList').contains(document.activeElement) ||
            $('observationList').querySelector('details[open] video[src]');
        if (quiet && (interacting() || $('reviewPanel').ariaBusy === 'true')) return;
        const request = ++reviewRequest;
        const form = $('reviewFilters');
        const params = new URLSearchParams();
        for (const [name, value] of new FormData(form)) {
            if (value.trim()) params.set(name, value.trim());
        }
        summarizeFilters(form);
        const f = form.elements;
        if (!form.checkValidity() || (f.start.value && f.end.value && f.start.value > f.end.value)) {
            $('reviewPanel').ariaBusy = 'false';
            $('reviewTotal').textContent = f.minimum.validity.valid ? '请检查起止日期' : '指标下限须为非负整数';
            releasePreviews();
            $('observationList').replaceChildren();
            $('reviewPages').hidden = true;
            return;
        }
        params.set('page', view.page);
        if (!quiet) {
            $('reviewPanel').ariaBusy = 'true';
            $('reviewTotal').textContent = '查询中…';
            $('reviewPrev').disabled = $('reviewNext').disabled = true;
        }
        try {
            const data = await api('/api/channel-radar/pilot/observations/review?' + params);
            if (request !== reviewRequest) return;
            if (quiet && interacting()) return;
            view.page = data.page;
            const pages = Math.ceil(data.total / data.limit);
            $('reviewTotal').textContent = '共 ' + data.total.toLocaleString('zh-CN') + ' 组作品';
            $('reviewPages').hidden = pages <= 1;
            $('reviewPrev').disabled = view.page <= 1;
            $('reviewNext').disabled = view.page >= pages;
            $('reviewPage').textContent = '第 ' + view.page + ' / ' + pages + ' 页';
            renderObservations(data.items);
        } catch (error) {
            if (request !== reviewRequest || quiet) return;
            $('reviewTotal').textContent = '查询失败';
            releasePreviews();
            $('reviewPages').hidden = true;
            $('observationList').innerHTML = '<div class="empty-cell">' + esc(errorText(error)) +
                ' <button type="button" class="text-button" data-retry-review>重试</button></div>';
        } finally {
            if (request === reviewRequest) $('reviewPanel').ariaBusy = 'false';
        }
    }

    function bindReview() {
        bindPreviews();
        const form = $('reviewFilters');
        const f = form.elements;
        for (const [key, title] of Object.entries(METRICS)) f.metric.add(new Option(title, key));
        for (const [type, [title, options]] of Object.entries(labelOptions)) {
            for (const [key, text] of Object.entries(options)) f.label.add(new Option(title + ' · ' + text, type + ':' + key));
        }
        function applyFilters(delay) {
            clearTimeout(searchTimer);
            reviewRequest++;
            reviews[state.activePanel].page = 1;
            searchTimer = setTimeout(() => loadObservations(), delay);
        }
        form.addEventListener('submit', event => { event.preventDefault(); applyFilters(0); });
        form.addEventListener('input', event => {
            if (event.target === f.q || event.target === f.minimum) applyFilters(250);
        });
        form.addEventListener('change', event => {
            if (event.target === f.q || event.target === f.minimum) return;
            if (event.target === f.label && f.label.value) f.review_status.value = 'reviewed';
            if (event.target === f.review_status && f.review_status.value === 'unreviewed') f.label.value = '';
            applyFilters(0);
        });
        $('toggleReviewFilters').addEventListener('click', () => showAdvanced($('reviewAdvanced').hidden));
        $('resetReview').addEventListener('click', () => { clearTimeout(searchTimer); openReview(true); });
        function turnPage(step) {
            reviews[state.activePanel].page += step;
            loadObservations();
            $('reviewPanel').scrollIntoView({ block: 'start' });
        }
        $('reviewPrev').addEventListener('click', () => turnPage(-1));
        $('reviewNext').addEventListener('click', () => turnPage(1));
        $('reviewBaselines').addEventListener('toggle', () => {
            if ($('reviewBaselines').open) loadBaselines().catch(error => toast(errorText(error), true));
        });
        $('observationList').addEventListener('input', event => {
            const card = event.target.closest('[data-observation-id]');
            if (!card) return;
            const draft = { reason: card.querySelector('[data-label-reason]').value };
            card.querySelectorAll('[data-label-type]').forEach(field => { draft[field.dataset.labelType] = field.value; });
            drafts.set(card.dataset.observationId, draft);
        });
    }

    async function loadBaselines() {
        var data = await api('/api/channel-radar/pilot/baselines?limit=300');
        var items = data.items || [];
        $('baselineCount').textContent = items.length + ' 条，仅代表当前人工样本';
        if (!items.length) {
            $('baselineList').innerHTML = '<p class="small text-muted">尚无人工基准。可从官方微信客户端复核后录入，用于估算账号和关键词结果覆盖。</p>';
            return;
        }
        $('baselineList').innerHTML = items.slice(0, 100).map(function (item) {
            return '<div class="channel-radar-baseline-item"><div><div class="channel-radar-baseline-title">' + esc(item.title || item.platform_video_id || '未命名作品') + '</div>' +
                '<div class="channel-radar-baseline-meta">' + esc(item.target_label) + ' · ' + esc(item.account_name || '账号未注明') + ' · 观测 ' + esc(time(item.observed_at)) +
                (item.platform_video_id ? ' · ID ' + esc(item.platform_video_id) : '') +
                (item.metrics && Object.values(item.metrics).some(function (v) { return v != null; }) ? ' · 指标 ' + Object.entries(item.metrics).filter(function (e) { return e[1] != null; }).map(function (e) { return esc(METRICS[e[0]] || e[0]) + ' ' + Number(e[1]).toLocaleString('zh-CN'); }).join('、') : '') +
                (item.canonical_url ? ' · <a href="' + esc(item.canonical_url) + '" target="_blank" rel="noopener noreferrer">作品页</a>' : '') +
                (item.reason ? ' · ' + esc(item.reason) : '') + '</div></div>' +
                '<button class="btn btn-soft btn-sm" type="button" data-delete-baseline="' + esc(item.id) + '">删除</button></div>';
        }).join('');
    }
    function pct(value) { return value == null ? '样本不足' : (Number(value) * 100).toFixed(1) + '%'; }
    async function loadReport() {
        var data = await api('/api/channel-radar/pilot/report');
        var segments = data.segments || {};
        $('reportSummary').innerHTML = ['account', 'keyword'].map(function (key) {
            var item = segments[key] || {};
            var verdict = item.recommendation === 'insufficient_data' ? '样本不足' : '需继续复核';
            var tone = item.sample_sufficient ? 'warn' : 'bad';
            var providerRows = (item.providers || []).map(function (provider) {
                var recommendationText = ({ go: 'Go', conditional: 'Conditional', no_go: 'No-Go', insufficient_data: '样本不足' })[provider.recommendation] || '继续复核';
                var recommendationTone = provider.recommendation === 'go' ? 'good' : (provider.recommendation === 'no_go' ? 'bad' : 'warn');
                return '<section class="report-provider-row"><div class="report-provider-head"><strong>' + esc(PROVIDERS[provider.provider_id] || provider.provider_id) + '</strong>' +
                    status(recommendationText, recommendationTone) + '</div><div class="report-provider-metrics">' +
                    '<span>人工判定 ' + Number(provider.label_decision_count || 0) + '</span>' +
                    '<span>运行成功率 ' + esc(pct(provider.success_rate)) + '</span>' +
                    '<span>字段完整度 ' + esc(pct(provider.field_completeness)) + '</span>' +
                    '<span>' + (key === 'keyword' ? '相关精确率 ' + esc(pct(provider.relevance_precision)) : '身份匹配率 ' + esc(pct(provider.account_identity_accuracy))) + '</span>' +
                    '<span>客户端基准覆盖 ' + esc(pct(provider.baseline_coverage_rate)) + '（' + Number(provider.baseline_matchable_count || 0) + ' 条可对照）</span>' +
                    '<span>稳定 ID ' + esc(pct(provider.stable_id_rate)) + '</span>' +
                    '<span>P95 耗时 ' + (provider.latency_p95_ms == null ? '样本不足' : Number(provider.latency_p95_ms) + ' ms') + '</span>' +
                    '</div><p class="report-provider-note">' + esc(provider.recommendation_note || '') + '</p></section>';
            }).join('');
            return '<article class="channel-radar-report-card"><h3>' + esc(item.title || KINDS[key]) + '</h3><div class="channel-radar-report-state">' +
                status(verdict, tone) + '</div><div class="channel-radar-report-metrics">' +
                '<div class="channel-radar-report-metric">目标<strong>' + Number(item.target_count || 0) + '</strong></div>' +
                '<div class="channel-radar-report-metric">运行<strong>' + Number(item.run_count || 0) + '</strong></div>' +
                '<div class="channel-radar-report-metric">观测作品<strong>' + Number(item.observation_count || 0) + '</strong></div>' +
                '<div class="channel-radar-report-metric">人工客户端样本<strong>' + Number(item.baseline_count || 0) + '（可对照 ' + Number(item.baseline_matchable_count || 0) + '）</strong></div>' +
                '<div class="channel-radar-report-metric">人工复核<strong>' + Number(item.reviewed_count || 0) + '</strong></div>' +
                '<div class="channel-radar-report-metric">运行成功率<strong>' + esc(pct(item.success_rate)) + '</strong></div>' +
                '<div class="channel-radar-report-metric">字段完整度<strong>' + esc(pct(item.field_completeness)) + '</strong></div>' +
                '<div class="channel-radar-report-metric">相关结果精确率<strong>' + esc(pct(item.relevance_precision)) + '</strong></div>' +
                '<div class="channel-radar-report-metric">记录费用<strong>' + esc(money(item.cost_usd)) + '</strong></div></div>' +
                (providerRows ? '<div class="report-provider-list"><h4>按来源</h4>' + providerRows + '</div>' : '<p class="small text-muted">尚无来源运行记录。</p>') + '</article>';
        }).join('');
    }
    function keystreamStatusInfo(status) {
        if (!status) return ['解密组件状态未知：无法读取密钥流诊断信息', true];
        if (status.mode_valid === false) return ['解密未就绪：WECHAT_CHANNELS_KEYSTREAM_MODE 取值无效', true];
        var effective = status.effective_mode || status.mode || '';
        if (effective === 'local_wasm') {
            if (!status.worker_html_ready) return ['解密未就绪：缺少 static/wechat-decrypt/worker.html', true];
            if (!status.wasm_assets_ready) return ['解密未就绪：缺少本地 WASM 资产（首次下载需要联网并校验 sha256）', true];
            if (!status.playwright_importable) return ['解密未就绪：未安装 Playwright（可配置 sidecar 作为替代）', true];
            return ['解密：本地官方 WASM（就绪）', false];
        }
        if (effective === 'sidecar') {
            return status.sidecar_configured
                ? ['解密：外部 sidecar（已配置 WECHAT_CHANNELS_KEYSTREAM_API_URL）', false]
                : ['解密未就绪：选择了 sidecar 模式但未配置 WECHAT_CHANNELS_KEYSTREAM_API_URL', true];
        }
        if (effective === 'python') return ['解密：纯 Python 实验模式（可能无法解密官方视频）', true];
        return ['解密组件状态：' + effective, false];
    }
    function renderKeystreamStatus() {
        var node = $('keystreamStatus');
        if (!node) return;
        var info = keystreamStatusInfo(state.keystream);
        node.textContent = info[0];
        node.className = 'credential-hint' + (info[1] ? ' missing' : '');
    }
    function renderSettingsForm() {
        var settings = state.settings || {};
        $('pilotEnabled').checked = Boolean(settings.enabled);
        $('scheduleCron').value = settings.schedule_cron || '0 8,14,20 * * *';
        $('requestTimeout').value = Number(settings.request_timeout_sec || 30);
        $('settingsProviderList').innerHTML = state.providers.map(function (p) {
            return '<article class="settings-provider-card" data-provider-settings="' + esc(p.id) + '"><div class="settings-provider-card-head"><strong>' + esc(p.name) +
                '</strong><label class="channel-radar-check-row"><input type="checkbox" data-provider-enabled' + (p.enabled ? ' checked' : '') +
                '> 启用来源</label></div><div class="settings-provider-fields">' +
                '<label class="provider-key-field"><span class="field-label">API Key</span><input class="form-control" data-provider-api-key type="password" autocomplete="new-password" spellcheck="false" maxlength="8192" placeholder="' +
                (p.credential_configured ? '已配置，留空保留当前密钥' : '粘贴 ' + esc(p.credential_env)) + '"></label>' +
                '<label><span class="field-label">每日调用上限</span><input class="form-control" data-provider-calls type="number" min="1" max="500" value="' + Number(p.max_daily_calls || 60) + '"></label>' +
                '<label><span class="field-label">每日费用上限（USD）</span><input class="form-control" data-provider-spend type="number" min="0.01" max="100" step="0.01" value="' + Number(p.max_daily_spend_usd || 1) + '"></label>' +
                '<label><span class="field-label">单次调用费用估算（USD）</span><input class="form-control" data-provider-estimate type="number" min="0.001" max="10" step="0.001" value="' +
                (p.estimated_unit_cost_usd == null ? '' : Number(p.estimated_unit_cost_usd)) + '" placeholder="先确认供应商计费"></label></div>' +
                '<label class="channel-radar-check-row provider-key-clear"><input type="checkbox" data-provider-clear' +
                (p.local_credential_configured ? '' : ' disabled') + '> 清除页面保存的密钥</label>' +
                '<p class="credential-hint' + (p.credential_configured ? '' : ' missing') + '">' +
                (p.credential_source === 'environment' ? '当前密钥来自运行环境变量 ' + esc(p.credential_env) + '，它优先于页面保存的密钥。' :
                    (p.credential_source === 'secure_store' ? '密钥已在本机加密保存（' + esc(p.credential_storage || '系统加密存储') + '）。页面不会回显密钥。' : '尚未配置密钥。保存时使用 ' + esc(p.credential_storage || '系统加密存储') + '，不会写入普通设置或返回浏览器。')) +
                '</p></article>';
        }).join('');
        renderKeystreamStatus();
    }
    function showModal(id) {
        $(id).hidden = false;
        var first = $(id).querySelector('input:not([disabled]), select:not([disabled]), button:not([disabled])');
        if (first) first.focus();
    }
    function closeModal(id) { $(id).hidden = true; }
    function setTargetKind() {
        var account = $('targetKind').value === 'account';
        $('accountRefFields').hidden = !account;
        $('keywordRefFields').hidden = account;
        $('targetValueLabel').hidden = true;
        $('targetValue').required = false;
        $('keywordQuery').required = !account;
        $('targetLabel').placeholder = account ? '例如：某某视频号' : '例如：AI 办公自动化赛道';
    }
    function openTargetDialog() {
        $('targetForm').reset();
        $('accountResolveResults').innerHTML = '';
        $('targetEnabled').checked = false;
        setTargetKind();
        showModal('targetBackdrop');
    }
    function openBaselineDialog() {
        var candidates = state.targets;
        if (!candidates.length) {
            toast('请先添加账号或关键词目标', true);
            return;
        }
        $('baselineForm').reset();
        $('baselineTargetId').innerHTML = candidates.map(function (target) {
            return '<option value="' + esc(target.id) + '">' + esc(KINDS[target.kind] + ' · ' + target.label) + '</option>';
        }).join('');
        showModal('baselineBackdrop');
    }
    async function saveBaseline(event) {
        event.preventDefault();
        var published = $('baselinePublishedAt').value;
        if (published) published = published + ':00+08:00';
        try {
            await api('/api/channel-radar/pilot/baselines', json('POST', {
                target_id: $('baselineTargetId').value,
                title: $('baselinePostTitle').value.trim(),
                platform_video_id: $('baselineVideoId').value.trim() || null,
                canonical_url: $('baselineUrl').value.trim() || null,
                platform_account_id: $('baselineAccountId').value.trim() || null,
                account_name: $('baselineAccountName').value.trim() || null,
                published_at: published || null,
                metrics: {
                    likes: $('baselineLikes').value === '' ? null : Number($('baselineLikes').value),
                    comments: $('baselineComments').value === '' ? null : Number($('baselineComments').value),
                    shares: $('baselineShares').value === '' ? null : Number($('baselineShares').value),
                    favorites: $('baselineFavorites').value === '' ? null : Number($('baselineFavorites').value),
                    views: $('baselineViews').value === '' ? null : Number($('baselineViews').value)
                },
                reason: $('baselineReason').value.trim() || null
            }));
            closeModal('baselineBackdrop');
            toast('微信客户端基准已保存');
            await loadBaselines();
            await loadObservations();
            await loadReport();
        } catch (error) { toast(errorText(error), true); }
    }
    async function deleteBaseline(id) {
        if (!window.confirm('删除这条人工基准样本？')) return;
        try {
            await api('/api/channel-radar/pilot/baselines/' + encodeURIComponent(id), { method: 'DELETE' });
            toast('人工基准已删除');
            await loadBaselines();
            await loadObservations();
            await loadReport();
        } catch (error) { toast(errorText(error), true); }
    }
    function settingsPayload() {
        var providers = {};
        document.querySelectorAll('[data-provider-settings]').forEach(function (card) {
            var estimate = card.querySelector('[data-provider-estimate]').value.trim();
            var apiKey = card.querySelector('[data-provider-api-key]').value;
            providers[card.dataset.providerSettings] = {
                enabled: card.querySelector('[data-provider-enabled]').checked,
                max_daily_calls: Number(card.querySelector('[data-provider-calls]').value),
                max_daily_spend_usd: Number(card.querySelector('[data-provider-spend]').value),
                estimated_unit_cost_usd: estimate ? Number(estimate) : null,
                api_key: apiKey,
                clear_api_key: card.querySelector('[data-provider-clear]').checked
            };
        });
        return { enabled: $('pilotEnabled').checked, schedule_cron: $('scheduleCron').value.trim(),
            request_timeout_sec: Number($('requestTimeout').value), providers: providers };
    }
    async function saveSettings(event) {
        event.preventDefault();
        try {
            state.settings = await api('/api/channel-radar/pilot/settings', json('PUT', settingsPayload()));
            document.querySelectorAll('[data-provider-api-key]').forEach(function (input) { input.value = ''; });
            closeModal('settingsBackdrop');
            toast('试点设置已保存');
            await refreshData();
        } catch (error) { toast(errorText(error), true); }
    }
    function estimateTargets(targets) {
        var result = {};
        state.providers.forEach(function (provider) {
            if (!provider.ready) return;
            var count = targets.filter(function (t) {
                return t.kind === 'keyword' || Boolean((t.provider_refs || {})[provider.id]);
            }).reduce(function (total, t) {
                return total + (t.kind === 'keyword' ? 1 + ((t.config && t.config.synonyms) || []).length : 1);
            }, 0);
            if (count) result[provider.id] = { count: count, cost: count * Number(provider.estimated_unit_cost_usd || 0) };
        });
        return result;
    }
    async function enqueueProbe(ids) {
        var targets = state.targets.filter(function (t) { return ids ? ids.indexOf(t.id) >= 0 : t.enabled; });
        if (!targets.length) { toast('请先添加监控目标', true); return; }
        var estimates = estimateTargets(targets);
        var lines = Object.entries(estimates).map(function (e) {
            return (PROVIDERS[e[0]] || e[0]) + ' ' + e[1].count + ' 次，约 $' + e[1].cost.toFixed(3);
        });
        var confirmText = '将为 ' + targets.length + ' 个目标创建采样任务。\n' +
            (lines.length ? lines.join('；') : '当前没有可用来源，请检查试点设置和账号标识。') +
            '\n实际费用以供应商账单为准。继续吗？';
        if (!window.confirm(confirmText)) return;
        try {
            var result = await api('/api/channel-radar/pilot/probes', json('POST', { target_ids: ids || null }));
            toast('已加入 ' + result.queued_count + ' 个采样请求');
            await refreshData();
            setPanel('runs');
        } catch (error) { toast(errorText(error), true); }
    }
    async function saveTarget(event) {
        event.preventDefault();
        var kind = $('targetKind').value;
        var label = $('targetLabel').value.trim();
        var refs = {};
        var value;
        var config = {};
        if (kind === 'account') {
            if ($('anydataAccountId').value.trim()) refs.anydata = $('anydataAccountId').value.trim();
            if ($('tikhubUsername').value.trim()) refs.tikhub = $('tikhubUsername').value.trim();
            value = label;
        } else {
            value = $('keywordQuery').value.trim();
            config.synonyms = $('keywordSynonyms').value.split(/[，,]/).map(function (x) { return x.trim(); }).filter(Boolean).slice(0, 3);
            config.exclude_terms = $('keywordExcludes').value.split(/[，,]/).map(function (x) { return x.trim(); }).filter(Boolean).slice(0, 3);
        }
        try {
            await api('/api/channel-radar/pilot/targets', json('POST', {
                kind: kind, label: label, normalized_value: value, provider_refs: refs,
                config: config, enabled: $('targetEnabled').checked
            }));
            closeModal('targetBackdrop');
            toast('监控目标已保存');
            await refreshData();
            setPanel('targets');
        } catch (error) { toast(errorText(error), true); }
    }
    async function toggleTarget(id, enabled) {
        try {
            await api('/api/channel-radar/pilot/targets/' + encodeURIComponent(id), json('PUT', { enabled: enabled }));
            toast(enabled ? '目标已启用' : '目标已暂停');
            await refreshData();
        } catch (error) { toast(errorText(error), true); }
    }
    async function deleteTarget(id) {
        if (!window.confirm('删除目标后仍保留已有采样记录，但无法继续跟踪。确定删除吗？')) return;
        try {
            await api('/api/channel-radar/pilot/targets/' + encodeURIComponent(id), { method: 'DELETE' });
            toast('目标已删除');
            await refreshData();
        } catch (error) { toast(errorText(error), true); }
    }
    async function retryRun(id) {
        try {
            var result = await api('/api/channel-radar/pilot/runs/' + encodeURIComponent(id) + '/retry', { method: 'POST' });
            toast('已创建重试任务');
            await loadRuns();
            setPanel('runs');
            return result;
        } catch (error) { toast(errorText(error), true); }
    }
    async function resolveAccount() {
        var query = $('accountSearchQuery').value.trim();
        if (!query) { toast('请输入视频号名称', true); return; }
        var button = $('resolveAccountBtn');
        button.disabled = true;
        button.textContent = '查询中…';
        $('accountResolveResults').innerHTML = '<span class="small text-muted">请求已排队，等待来源返回候选账号…</span>';
        try {
            var queued = await api('/api/channel-radar/pilot/targets/resolve-account', json('POST', { query: query }));
            var detail = null;
            for (var attempt = 0; attempt < 45; attempt += 1) {
                await new Promise(function (resolve) { setTimeout(resolve, 1200); });
                detail = await api('/api/channel-radar/pilot/runs/' + encodeURIComponent(queued.run_id));
                if (detail.status !== 'pending' && detail.status !== 'running') break;
            }
            var accounts = detail && detail.summary && detail.summary.accounts || [];
            if (!detail || detail.status !== 'succeeded') {
                $('accountResolveResults').innerHTML = '<span class="small text-muted">' + esc((detail && detail.error_message) || '查询仍在等待或未完成，请稍后查看运行记录。') + '</span>';
                return;
            }
            if (!accounts.length) {
                $('accountResolveResults').innerHTML = '<span class="small text-muted">来源未返回匹配账号，请确认名称。</span>';
                return;
            }
            $('accountResolveResults').innerHTML = accounts.map(function (item) {
                return '<div class="account-result-option"><span><strong>' + esc(item.name || '未命名账号') + '</strong><br><span class="small text-muted">' +
                    esc(item.account_id || '未返回账号 ID') + '</span></span><button class="btn btn-soft btn-sm" type="button" data-account-id="' +
                    esc(item.account_id || '') + '" data-account-name="' + esc(item.name || '') + '">选择</button></div>';
            }).join('');
            await loadRuns();
        } catch (error) {
            $('accountResolveResults').innerHTML = '<span class="small text-muted">' + esc(errorText(error)) + '</span>';
        } finally {
            button.disabled = false;
            button.textContent = '搜索账号';
        }
    }
    async function saveLabels(button) {
        var card = button.closest('[data-observation-id]');
        var id = button.dataset.saveLabels;
        var reason = card.querySelector('[data-label-reason]').value.trim();
        var updates = Array.from(card.querySelectorAll('[data-label-type]')).filter(function (el) { return el.value; }).map(function (el) {
            return { label_type: el.dataset.labelType, label_value: el.value, reason: reason };
        });
        if (!updates.length) { toast('请至少选择一项人工标签', true); return; }
        button.disabled = true;
        try {
            for (var i = 0; i < updates.length; i += 1) {
                await api('/api/channel-radar/pilot/labels/' + encodeURIComponent(id), json('PUT', updates[i]));
            }
            drafts.delete(id);
            toast('人工标注已保存');
            await loadObservations();
            if (state.activePanel === 'report') await loadReport();
        } catch (error) { toast(errorText(error), true); }
        finally { button.disabled = false; }
    }
    async function fetchObservationDetail(button) {
        var observationId = button.dataset.fetchDetail;
        var provider = state.providers.find(function (item) { return item.id === 'tikhub'; });
        var estimate = Number(provider && provider.estimated_unit_cost_usd || 0.01);
        if (!window.confirm('将对这条作品调用 TikHub 视频详情接口。预估费用约 $' + estimate.toFixed(3) + '，实际费用以 TikHub 账单为准。继续吗？')) return;
        button.disabled = true;
        fetching.add(observationId);
        var originalText = button.textContent;
        button.textContent = '正在排队…';
        try {
            var queued = await api('/api/channel-radar/pilot/observations/' + encodeURIComponent(observationId) + '/fetch-detail', { method: 'POST' });
            toast(queued.already_queued ? '这条作品的详情查询已在队列中' : '详情补充已入队，系统会按费用上限执行');
            await loadRuns();
            var detail = null;
            for (var attempt = 0; attempt < 50; attempt += 1) {
                await new Promise(function (resolve) { setTimeout(resolve, 1200); });
                detail = await api('/api/channel-radar/pilot/runs/' + encodeURIComponent(queued.run_id));
                if (detail.status !== 'pending' && detail.status !== 'running') break;
            }
            if (detail && detail.status === 'succeeded') {
                var fields = (detail.summary && detail.summary.updated_fields) || [];
                toast(fields.length ? '详情已获取，补全 ' + fields.length + ' 个字段' : 'TikHub 响应成功，但没有返回新的可用字段');
            } else if (detail && detail.status !== 'pending' && detail.status !== 'running') {
                toast(detail.error_message || (detail.status === 'budget_blocked' ? '详情调用被今日费用限额阻止' : '详情补充失败'), true);
            } else {
                toast('详情仍在队列中，可在运行记录中查看进度');
            }
            await refreshData();
        } catch (error) {
            toast(errorText(error), true);
        } finally {
            fetching.delete(observationId);
            await loadObservations();
            if (button.isConnected) {
                button.disabled = false;
                button.textContent = originalText;
            }
        }
    }
    function triggerVideoDownload(download) {
        var anchor = document.createElement('a');
        anchor.href = download.download_url;
        anchor.download = download.filename || '';
        anchor.rel = 'noopener';
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
    }
    function formatBytes(value) {
        var bytes = Number(value || 0);
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
    }
    function setDownloadProgress(message, percent, path, details) {
        var panel = $('downloadProgress');
        if (!panel) return;
        panel.hidden = false;
        $('downloadProgressMessage').textContent = message || '';
        var bar = $('downloadProgressBar');
        if (percent == null) {
            bar.removeAttribute('value');
            $('downloadProgressPercent').textContent = details || '';
        } else {
            bar.value = Math.max(0, Math.min(100, Number(percent)));
            $('downloadProgressPercent').textContent = details || (Math.round(percent) + '%');
        }
        var pathNode = $('downloadProgressPath');
        pathNode.hidden = !path;
        pathNode.textContent = path ? '保存位置：' + path : '';
    }
    async function saveVideoToDownloads(download) {
        var tauri = window.__TAURI__;
        if (!tauri || !tauri.core || typeof tauri.core.invoke !== 'function') {
            triggerVideoDownload(download);
            setDownloadProgress('浏览器已接收下载。保存位置由浏览器下载设置决定。', null, '', '请检查浏览器下载列表');
            toast('已交给浏览器下载，具体保存位置由浏览器设置决定');
            return null;
        }
        setDownloadProgress('视频已准备好，正在保存到 Windows“下载”文件夹…', null, '', '正在连接本机文件服务');
        var unlisten = null;
        try {
            if (tauri.event && typeof tauri.event.listen === 'function') {
                unlisten = await tauri.event.listen('channel-radar-download-progress', function (event) {
                    var progress = event.payload || {};
                    var details = progress.totalBytes
                        ? formatBytes(progress.downloadedBytes) + ' / ' + formatBytes(progress.totalBytes)
                        : formatBytes(progress.downloadedBytes) + ' 已接收';
                    setDownloadProgress('正在保存 ' + (progress.filename || download.filename || '视频.mp4') + '…', progress.percent, '', details);
                });
            }
            var savedPath = await tauri.core.invoke('save_channel_radar_video', {
                downloadUrl: download.download_url,
                filename: download.filename || '视频.mp4'
            });
            setDownloadProgress('下载完成，文件已保存。', 100, savedPath, '100%');
            toast('视频已保存到：' + savedPath);
            return savedPath;
        } catch (error) {
            var saveFailure = errorText(error, '保存失败');
            setDownloadProgress('保存失败：' + saveFailure, null, '', '请重试或查看应用日志');
            throw new Error(saveFailure);
        } finally {
            if (typeof unlisten === 'function') unlisten();
        }
    }
    async function downloadObservationVideo(button, observationIdOverride) {
        var observationId = observationIdOverride || button.dataset.downloadVideo;
        var provider = state.providers.find(function (item) { return item.id === 'tikhub'; });
        var estimate = Number(provider && provider.estimated_unit_cost_usd || 0.01);
        if (!window.confirm('将获取 TikHub 新鲜详情、下载加密媒体并在本机解密。首次下载或缓存过期后的重新下载会调用一次 TikHub 详情（计费），预计费用约 $' + estimate.toFixed(3) + '，实际以账单为准；缓存有效期内再次下载免费。继续吗？')) return;
        button.disabled = true;
        var originalText = button.textContent;
        button.textContent = '正在准备下载…';
        $('downloadProgressTitle').textContent = '视频下载';
        setDownloadProgress('正在提交后台任务并获取视频…', null, '', '正在等待 TikHub 详情与媒体解密');
        try {
            var queued = await api('/api/channel-radar/pilot/observations/' + encodeURIComponent(observationId) + '/download', { method: 'POST' });
            if (queued.cached && queued.download) {
                await loadObservations();
                await saveVideoToDownloads(queued.download);
                return;
            }
            var runId = queued.run_id;
            if (!runId) throw new Error('下载任务未成功入队');
            toast(queued.already_queued ? '该视频下载任务已在队列中，继续等待结果' : '视频下载已排队，后台会获取媒体并解密');
            await loadRuns();
            var detail = null;
            for (var attempt = 0; attempt < 240; attempt += 1) {
                await new Promise(function (resolve) { setTimeout(resolve, 1500); });
                detail = await api('/api/channel-radar/pilot/runs/' + encodeURIComponent(runId));
                if (detail.status !== 'pending' && detail.status !== 'running') break;
                if (attempt % 10 === 9) {
                    button.textContent = '后台处理中…';
                    setDownloadProgress('正在获取详情、下载媒体并解密…', null, '', '后台任务仍在运行，请稍候');
                }
            }
            if (detail && detail.status === 'succeeded' && detail.summary && detail.summary.download_url) {
                await loadObservations();
                await saveVideoToDownloads(detail.summary);
            } else if (detail && (detail.status === 'pending' || detail.status === 'running')) {
                setDownloadProgress('任务仍在后台运行，视频尚未保存到下载文件夹。', null, '', '稍后可在运行记录中重试下载');
                toast('后台仍在处理下载任务，可在运行记录查看进度');
            } else if (detail && detail.status === 'succeeded') {
                var cacheMessage = '下载任务已完成，但缓存文件已失效或被清理，请重新下载';
                setDownloadProgress(cacheMessage, null, '', '缓存不可用');
                toast(cacheMessage, true);
            } else if (detail) {
                var failure = detail.error_message || (detail.status === 'budget_blocked' ? '下载任务被今日费用或调用上限阻止' : '视频下载失败');
                setDownloadProgress(failure, null, '', '下载任务未完成');
                toast(failure, true);
            } else {
                setDownloadProgress('后台仍在处理下载任务。', null, '', '可在运行记录中查看任务状态');
                toast('下载仍在队列中，请在运行记录查看状态');
            }
            await loadRuns().catch(function () {});
        } catch (error) {
            var downloadFailure = errorText(error, '视频下载失败');
            setDownloadProgress('下载失败：' + downloadFailure, null, '', '请重试，或查看运行记录中的错误信息');
            toast(downloadFailure, true);
        } finally {
            if (button.isConnected) {
                button.disabled = false;
                button.textContent = originalText;
            }
        }
    }
    function setPanel(name) {
        clearTimeout(searchTimer);
        reviewRequest++;
        const previous = reviews[state.activePanel];
        if (previous) {
            pausePreviews();
            previous.filters = Object.fromEntries(new FormData($('reviewFilters')));
            previous.advanced = !$('reviewAdvanced').hidden;
        }
        $('reviewPanel').dataset.panelBody = name === 'fetched' ? 'fetched' : 'review';
        state.activePanel = name;
        document.querySelectorAll('.channel-radar-tab').forEach(function (button) {
            var active = button.dataset.panel === name;
            button.classList.toggle('active', active);
            button.setAttribute('aria-selected', String(active));
        });
        document.querySelectorAll('[data-panel-body]').forEach(function (panel) { panel.hidden = panel.dataset.panelBody !== name; });
        if (name === 'targets') renderTargets();
        if (name === 'runs') renderRuns();
        if (reviews[name]) openReview();
        if (name === 'report') loadReport().catch(function (error) { toast(errorText(error), true); });
    }
    function schedulePoll() {
        if (state.pollTimer) clearInterval(state.pollTimer);
        state.pollTimer = null;
        if (!state.shellActive || !state.runs.some(function (r) { return r.status === 'pending' || r.status === 'running'; })) return;
        state.pollTimer = setInterval(function () {
            loadRuns().then(function () {
                if (reviews[state.activePanel]) loadObservations(true);
                if (state.activePanel === 'report') loadReport().catch(function () {});
            }).catch(function () {});
        }, 6500);
    }
    async function loadRuns() {
        var data = await api('/api/channel-radar/pilot/runs?limit=100');
        state.runs = data.items || [];
        renderRuns();
        renderOverview();
        schedulePoll();
    }
    async function refreshData() {
        var values = await Promise.all([
            api('/api/channel-radar/pilot/settings'),
            api('/api/channel-radar/pilot/providers'),
            api('/api/channel-radar/pilot/targets'),
            api('/api/channel-radar/pilot/runs?limit=100')
        ]);
        state.settings = values[0];
        state.providers = values[1].providers || [];
        state.keystream = values[1].keystream || null;
        state.targets = values[2].items || [];
        state.maxTargets = values[2].max_targets;
        state.runs = values[3].items || [];
        renderKeystreamStatus();
        renderProviderFilter();
        renderReviewTargetFilter();
        renderTargets();
        renderRuns();
        renderOverview();
        schedulePoll();
    }
    function bind() {
        document.querySelectorAll('.channel-radar-tab').forEach(function (button) {
            button.addEventListener('click', function () { setPanel(button.dataset.panel); });
        });
        document.querySelectorAll('[data-open-panel]').forEach(function (button) {
            button.addEventListener('click', function () { setPanel(button.dataset.openPanel); });
        });
        document.querySelectorAll('[data-open-target-dialog]').forEach(function (button) { button.addEventListener('click', openTargetDialog); });
        document.querySelectorAll('[data-close-modal]').forEach(function (button) {
            button.addEventListener('click', function () { closeModal(button.dataset.closeModal); });
        });
        document.querySelectorAll('.channel-radar-modal-backdrop').forEach(function (backdrop) {
            backdrop.addEventListener('click', function (event) { if (event.target === backdrop) backdrop.hidden = true; });
        });
        $('settingsOpenBtn').addEventListener('click', function () { renderSettingsForm(); showModal('settingsBackdrop'); });
        $('addTargetBtn').addEventListener('click', openTargetDialog);
        $('probeAllBtn').addEventListener('click', function () { enqueueProbe(null); });
        $('refreshProvidersBtn').addEventListener('click', function () { refreshData().catch(function (e) { toast(e.message, true); }); });
        $('refreshRunsBtn').addEventListener('click', function () { loadRuns().catch(function (e) { toast(e.message, true); }); });
        $('targetKindFilter').addEventListener('change', renderTargets);
        $('targetStateFilter').addEventListener('change', renderTargets);
        bindReview();
        $('settingsForm').addEventListener('submit', saveSettings);
        $('targetForm').addEventListener('submit', saveTarget);
        $('targetKind').addEventListener('change', setTargetKind);
        $('resolveAccountBtn').addEventListener('click', resolveAccount);
        $('addBaselineBtn').addEventListener('click', openBaselineDialog);
        $('baselineForm').addEventListener('submit', saveBaseline);
        $('targetTableBody').addEventListener('click', function (event) {
            var probe = event.target.closest('[data-target-probe]');
            if (probe) return enqueueProbe([probe.dataset.targetProbe]);
            var toggle = event.target.closest('[data-target-toggle]');
            if (toggle) return toggleTarget(toggle.dataset.targetToggle, toggle.dataset.enabled !== '1');
            var remove = event.target.closest('[data-target-delete]');
            if (remove) return deleteTarget(remove.dataset.targetDelete);
        });
        $('runTableBody').addEventListener('click', function (event) {
            var download = event.target.closest('[data-download-run]');
            if (download) {
                triggerVideoDownload({ download_url: download.dataset.downloadRun, filename: download.dataset.downloadFilename });
                return;
            }
            var redownload = event.target.closest('[data-redownload-observation]');
            if (redownload) {
                downloadObservationVideo(redownload, redownload.dataset.redownloadObservation);
                return;
            }
            var button = event.target.closest('[data-retry-run]');
            if (button) retryRun(button.dataset.retryRun);
        });
        $('observationList').addEventListener('click', function (event) {
            if (event.target.closest('[data-retry-review]')) return loadObservations();
            const metric = event.target.closest('[data-sort-metric]');
            if (metric) {
                $('reviewFilters').elements.sort.value = metric.dataset.sortMetric;
                reviews[state.activePanel].page = 1;
                if ($('observationList').getBoundingClientRect().top < 0) $('observationList').scrollIntoView();
                return loadObservations();
            }
            var button = event.target.closest('[data-save-labels]');
            if (button) saveLabels(button);
            var detailButton = event.target.closest('[data-fetch-detail]');
            if (detailButton) {
                event.preventDefault();
                return fetchObservationDetail(detailButton);
            }
            var downloadButton = event.target.closest('[data-download-video]');
            if (downloadButton) downloadObservationVideo(downloadButton);
        });
        $('baselineList').addEventListener('click', function (event) {
            var button = event.target.closest('[data-delete-baseline]');
            if (button) deleteBaseline(button.dataset.deleteBaseline);
        });
        $('downloadProgressClose').addEventListener('click', function () { $('downloadProgress').hidden = true; });
        $('accountResolveResults').addEventListener('click', function (event) {
            var button = event.target.closest('[data-account-id]');
            if (!button) return;
            $('anydataAccountId').value = button.dataset.accountId;
            if (button.dataset.accountName && !$('targetLabel').value.trim()) $('targetLabel').value = button.dataset.accountName;
            toast('已填入 AnyData 账号 ID');
        });
        window.addEventListener('message', function (event) {
            if (event.origin !== window.location.origin || event.source !== window.parent) return;
            if (!event.data || event.data.type !== 'ainews-tab-visibility') return;
            state.shellActive = Boolean(event.data.active);
            if (!state.shellActive) pausePreviews();
            if (!state.shellActive && state.pollTimer) {
                clearInterval(state.pollTimer);
                state.pollTimer = null;
            } else if (state.shellActive) refreshData().catch(function (e) { toast(e.message, true); });
        });
    }
    document.addEventListener('DOMContentLoaded', function () {
        bind();
        refreshData().catch(function (error) { pageMessage('无法加载试点数据：' + errorText(error)); });
    });
})();
