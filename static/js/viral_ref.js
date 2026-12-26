(function () {
    const uploadForm = document.getElementById('uploadForm');
    const scriptForm = document.getElementById('scriptForm');
    const uploadBtn = document.getElementById('uploadBtn');
    const scriptBtn = document.getElementById('scriptBtn');
    const uploadStatus = document.getElementById('uploadStatus');
    const tabVideoBtn = document.getElementById('tabVideoBtn');
    const tabScriptBtn = document.getElementById('tabScriptBtn');
    const jobList = document.getElementById('jobList');
    const refreshListBtn = document.getElementById('refreshListBtn');
    const detailEmpty = document.getElementById('detailEmpty');
    const detailContent = document.getElementById('detailContent');
    const detailTitle = document.getElementById('detailTitle');
    const detailStatus = document.getElementById('detailStatus');
    const detailMeta = document.getElementById('detailMeta');
    const detailVideo = document.getElementById('detailVideo');
    const blueprintPreview = document.getElementById('blueprintPreview');
    const analyzeBtn = document.getElementById('analyzeBtn');
    const deleteBtn = document.getElementById('deleteBtn');
    const segmentTimeline = document.getElementById('segmentTimeline');

    const byId = id => document.getElementById(id);
    const roleNames = {hook: '开场', problem: '问题', demo: '演示', evidence: '证据', compare: '对比', body: '讲解', cta: '收尾'};
    let poll;
    let currentJob;
    let selectedId = null;
    let jobsCache = [];
    let pickedArticleId = null;
    let matchedDraft = false;

    function statusLabel(status) {
        const map = {
            uploaded: '已上传',
            analyzing: '拆解中',
            analyzed: '已拆解',
            failed: '失败',
        };
        return map[status] || status || '—';
    }

    function platformLabel(p) {
        const map = { douyin: '抖音', channels: '视频号', other: '其他' };
        return map[p] || p || '其他';
    }

    function setStatus(text, isError) {
        if (!text) {
            uploadStatus.hidden = true;
            uploadStatus.textContent = '';
            return;
        }
        uploadStatus.hidden = false;
        uploadStatus.textContent = text;
        uploadStatus.style.color = isError ? '#f87171' : '';
    }

    async function fetchJobs() {
        const res = await fetch('/api/viral-ref/jobs?limit=100');
        if (!res.ok) throw new Error('加载任务列表失败');
        const data = await res.json();
        jobsCache = data.jobs || [];
        renderJobList();
    }

    function renderJobList() {
        jobList.innerHTML = '';
        if (!jobsCache.length) {
            const li = document.createElement('li');
            li.textContent = '暂无任务';
            li.style.padding = '0.5rem';
            li.style.color = 'var(--app-text-soft)';
            jobList.appendChild(li);
            return;
        }
        const q = byId('refSearch').value.trim().toLowerCase();
        jobsCache.filter(j => !q || j.title.toLowerCase().includes(q)).forEach((job) => {
            const li = document.createElement('li');
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = job.id === selectedId ? 'active' : '';
            const kind = job.source_kind === 'script' ? '文案' : '视频';
            btn.innerHTML = `<span class="kind-pill">${kind}</span>${escapeHtml(job.title || '未命名')}<span class="sub">${escapeHtml(statusLabel(job.status))} · ${escapeHtml(platformLabel(job.source_platform))}</span>`;
            btn.addEventListener('click', () => selectJob(job.id));
            li.appendChild(btn);
            jobList.appendChild(li);
        });
    }

    function escapeHtml(s) {
        return String(s ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/"/g, '&quot;');
    }

    async function selectJob(id) {
        clearTimeout(poll);
        selectedId = id;
        renderJobList();
        const res = await fetch(`/api/viral-ref/jobs/${encodeURIComponent(id)}`);
        if (!res.ok) {
            setStatus('无法加载任务详情', true);
            return;
        }
        const job = await res.json();
        if (selectedId === id) showDetail(job);
    }

    function showDetail(job) {
        clearTimeout(poll);
        currentJob = job;
        const busy = job.status === 'analyzing';
        const known = jobsCache.find(j => j.id === job.id);
        if (known) known.status = job.status;
        renderJobList();
        byId('importPanel').open = false;
        const canResume = !busy && job.can_resume;
        const resumeVision = canResume && job.resume_vision;
        const progress = canResume ? '已保存 ' + job.resume_frames + ' 张关键帧' +
            (resumeVision ? '，已分析 ' + job.resume_described + ' 张。继续本地拆解只使用本地结果。' : '，可继续拆解。') : '';
        byId('refProgress').textContent = [job.progress || job.error, progress].filter(Boolean).join(' · ');
        byId('resumeBtn').hidden = !canResume;
        byId('cancelBtn').hidden = !busy;
        byId('visionBtn').hidden = busy || job.source_kind !== 'video' || (!job.blueprint && !resumeVision);
        byId('visionBtn').textContent = resumeVision ? '继续画面分析' : '增强画面分析';
        analyzeBtn.hidden = busy;
        analyzeBtn.textContent = canResume ? '从头拆解' : (job.blueprint ? '重新拆解' : '开始拆解');
        deleteBtn.disabled = busy;
        if (busy) poll = setTimeout(() => selectJob(job.id).catch(() => setStatus('连接中断，请重新选择参考片', true)), 1400);
        const info = job.blueprint?.structure;
        const create = byId('createReference');
        create.hidden = job.status !== 'analyzed' || !job.blueprint?.segments?.length;
        create.href = '/media-agent?reference=' + encodeURIComponent(job.id);
        byId('createRemake').hidden = create.hidden || job.source_kind !== 'video';
        byId('createRemake').href = '/media-agent?remake=' + encodeURIComponent(job.id);
        byId('saveRecipe').hidden = create.hidden;
        byId('saveRecipe').href = create.href + '&save_recipe=1';
        const stats = byId('structure');
        stats.innerHTML = '';
        if (info && !busy) {
            const beats = info.beats.map(b => '<button type="button" data-seek="' + Number(b.start) + '">' +
                escapeHtml(b.label) + ' · ' + (b.end - b.start).toFixed(1) + 's</button>').join('');
            stats.innerHTML = '<strong>' + (info.estimated ? '按时间估算' : '参考结构') + ' · ' + Number(job.duration_sec).toFixed(1) +
                ' 秒 · ' + job.blueprint.segments.length + ' 段 · 中位时长 ' + Number(info.median_sec) + ' 秒</strong>' +
                (job.video_url ? '<div class="ref-beats">' + beats + '</div>' : '') +
                '<p class="hint">结构作用由规则推测，可逐段校正。' +
                escapeHtml((job.blueprint.notes || []).filter(n => /跳过|未得到|本地拆解/.test(n)).join(' ')) + '</p>';
            const labels = {frames: '画幅与取色', speech: '语音估算', inferred: '风格推测', suggested: '制作建议'};
            const notes = Object.entries(job.style_notes || {}).filter(([key]) => labels[key]);
            if (notes.length) {
                const rows = notes.map(([key, value]) => '<dt>' + labels[key] + '</dt><dd>' + escapeHtml(value) + '</dd>');
                stats.insertAdjacentHTML('beforeend', '<dl class="ref-style">' + rows.join('') + '</dl>');
            }
            const chunks = job.blueprint.transcript_chunks || [];
            if (chunks.length) {
                const transcript = chunks.map(chunk => {
                    const start = Number(chunk.start);
                    const jump = chunk.end <= job.duration_sec + 1
                        ? '<button type="button" data-seek="' + start + '">' + start.toFixed(1) + 's</button>'
                        : '未提供时间码';
                    return '<p>' + jump + ' ' + escapeHtml(chunk.text) + '</p>';
                });
                stats.insertAdjacentHTML('beforeend', '<details><summary>查看参考逐字稿</summary>' + transcript.join('') + '</details>');
            }
        }
        detailEmpty.hidden = true;
        detailContent.hidden = false;
        detailTitle.textContent = job.title || '未命名';
        detailStatus.textContent = statusLabel(job.status);
        detailStatus.className = 'badge' + (job.status === 'analyzed' ? ' analyzed' : job.status === 'failed' ? ' failed' : '');
        const kindLabel = job.source_kind === 'script' ? '文案' : '视频';
        const parts = [
            kindLabel,
            platformLabel(job.source_platform),
            job.original_filename || '',
            job.created_at || '',
        ].filter(Boolean);
        detailMeta.textContent = parts.join(' · ');
        const scriptPreview = document.getElementById('scriptPreview');
        const isScript = job.source_kind === 'script';
        if (detailVideo) {
            detailVideo.hidden = isScript || !job.video_url;
            if (job.video_url && !isScript) {
                if (detailVideo.getAttribute('src') !== job.video_url) detailVideo.src = job.video_url;
            } else {
                detailVideo.removeAttribute('src');
            }
        }
        if (scriptPreview) {
            if (isScript && job.script_text) {
                scriptPreview.hidden = false;
                scriptPreview.textContent = job.script_text;
            } else {
                scriptPreview.hidden = true;
                scriptPreview.textContent = '';
            }
        }
        if (job.blueprint) {
            blueprintPreview.textContent = JSON.stringify(job.blueprint, null, 2);
        } else if (job.error) {
            blueprintPreview.textContent = job.error;
        } else {
            blueprintPreview.textContent = '尚未拆解，可点击「重新拆解」。';
        }
        renderSegments(!busy && job.blueprint?.segments);
        setupNextStep(job);
        const ingestionLink = document.getElementById('ingestionLink');
        if (ingestionLink && job.id) {
            ingestionLink.href = `/ingestion-library?viral_ref_job=${encodeURIComponent(job.id)}`;
        }
    }

    function apiDetail(body) {
        const d = body && body.detail;
        if (typeof d === 'string') return d;
        if (Array.isArray(d) && d[0] && d[0].msg) return d.map((x) => x.msg).join('; ');
        return '';
    }

    function setNextStepState({ bind, match, render }) {
        const bindEl = document.getElementById('stepBind');
        const matchEl = document.getElementById('stepMatch');
        const renderEl = document.getElementById('stepRender');
        if (bindEl) bindEl.className = bind || '';
        if (matchEl) matchEl.className = match || '';
        if (renderEl) renderEl.className = render || '';
    }

    function setupNextStep(job) {
        const panel = document.getElementById('nextStepPanel');
        if (!panel) return;
        const ready = job.status === 'analyzed';
        panel.hidden = !ready;
        if (setupNextStep._job !== job.id) {
            pickedArticleId = null;
            matchedDraft = false;
            setupNextStep._job = job.id;
            const picked = document.getElementById('pickedArticle');
            const matchBtn = document.getElementById('matchAssetsBtn');
            const renderLink = document.getElementById('renderInLibraryLink');
            const thumbs = document.getElementById('matchedThumbs');
            const matchStatus = document.getElementById('matchStatus');
            if (picked) picked.hidden = true;
            if (matchBtn) matchBtn.disabled = true;
            if (renderLink) renderLink.hidden = true;
            if (thumbs) {
                thumbs.hidden = true;
                thumbs.innerHTML = '';
            }
            if (matchStatus) matchStatus.textContent = '';
        }
        if (!ready) return;
        if (!pickedArticleId) {
            setNextStepState({ bind: 'active', match: '', render: '' });
        }
        loadArticlePicks((document.getElementById('articleSearch')?.value || '').trim());
    }

    async function loadArticlePicks(q) {
        const list = document.getElementById('articlePickList');
        if (!list) return;
        const params = new URLSearchParams({ limit: '8', sort: 'published_desc' });
        if (q) params.set('q', q);
        try {
            const res = await fetch(`/api/ingestion/articles?${params}`);
            const body = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(apiDetail(body) || '搜索资讯失败');
            const articles = body.articles || [];
            if (!articles.length) {
                list.innerHTML = '<li class="hint">没有匹配的资讯，换个关键词试试。</li>';
                return;
            }
            list.innerHTML = articles.map((a) => {
                const active = a.id === pickedArticleId ? ' active' : '';
                return `<li><button type="button" class="${active}" data-id="${escapeHtml(a.id)}" data-title="${escapeHtml(a.title || '')}">${escapeHtml(a.title || a.id)}</button></li>`;
            }).join('');
            list.querySelectorAll('button[data-id]').forEach((btn) => {
                btn.addEventListener('click', () => pickArticle(btn.getAttribute('data-id'), btn.getAttribute('data-title')));
            });
        } catch (err) {
            list.innerHTML = `<li class="hint">${escapeHtml(err.message || '搜索失败')}</li>`;
        }
    }

    function pickArticle(id, title) {
        pickedArticleId = id;
        matchedDraft = false;
        const picked = document.getElementById('pickedArticle');
        const matchBtn = document.getElementById('matchAssetsBtn');
        const renderLink = document.getElementById('renderInLibraryLink');
        const thumbs = document.getElementById('matchedThumbs');
        const matchStatus = document.getElementById('matchStatus');
        if (picked) {
            picked.hidden = false;
            picked.textContent = `已选选题：${title || id}`;
        }
        if (matchBtn) matchBtn.disabled = !id;
        if (renderLink) renderLink.hidden = true;
        if (thumbs) {
            thumbs.hidden = true;
            thumbs.innerHTML = '';
        }
        if (matchStatus) matchStatus.textContent = '下一步：按分镜从素材库自动配图（不会跳去手搜）。';
        setNextStepState({ bind: 'done', match: 'active', render: '' });
        document.querySelectorAll('#articlePickList button').forEach((btn) => {
            btn.classList.toggle('active', btn.getAttribute('data-id') === id);
        });
    }

    async function matchAssetsForPicked() {
        if (!selectedId || !pickedArticleId) return;
        const matchBtn = document.getElementById('matchAssetsBtn');
        const matchStatus = document.getElementById('matchStatus');
        if (matchBtn) matchBtn.disabled = true;
        if (matchStatus) matchStatus.textContent = '正在绑定并按分镜检索素材库…';
        try {
            const linkRes = await fetch(`/api/viral-ref/articles/${encodeURIComponent(pickedArticleId)}/link`, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ job_id: selectedId }),
            });
            const linkBody = await linkRes.json().catch(() => ({}));
            if (!linkRes.ok) throw new Error(apiDetail(linkBody) || '绑定失败');
            const draftRes = await fetch(`/api/viral-ref/articles/${encodeURIComponent(pickedArticleId)}/generate-draft`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ confirm_overwrite: true }),
            });
            const draftBody = await draftRes.json().catch(() => ({}));
            if (!draftRes.ok) throw new Error(apiDetail(draftBody) || '配图失败');
            matchedDraft = true;
            const count = Number(draftBody.selected_count || 0);
            const queries = (draftBody.draft && draftBody.draft.viral_ref && draftBody.draft.viral_ref.slot_queries) || [];
            if (matchStatus) {
                matchStatus.textContent = queries.length
                    ? `已按 ${queries.length} 个分镜词配图，选中 ${count} 张。可去资讯库一键渲染。`
                    : `已生成草稿并选中 ${count} 张配图。可去资讯库一键渲染。`;
            }
            setNextStepState({ bind: 'done', match: 'done', render: 'active' });
            const renderLink = document.getElementById('renderInLibraryLink');
            if (renderLink) {
                renderLink.hidden = false;
                renderLink.href = `/ingestion-library?article_id=${encodeURIComponent(pickedArticleId)}&viral_ref_job=${encodeURIComponent(selectedId)}`;
            }
            await renderMatchedThumbs(pickedArticleId);
            setStatus('配图草稿已生成，未加入渲染队列');
        } catch (err) {
            if (matchStatus) matchStatus.textContent = err.message || '配图失败';
            setStatus(err.message || '配图失败', true);
        } finally {
            if (matchBtn) matchBtn.disabled = !pickedArticleId;
        }
    }

    async function renderMatchedThumbs(articleId) {
        const thumbs = document.getElementById('matchedThumbs');
        if (!thumbs) return;
        try {
            const res = await fetch(`/api/ingestion/articles/${encodeURIComponent(articleId)}`);
            const body = await res.json().catch(() => ({}));
            const images = body.selected_images || [];
            if (!images.length) {
                thumbs.hidden = true;
                thumbs.innerHTML = '';
                return;
            }
            thumbs.hidden = false;
            thumbs.innerHTML = images.map((img) => {
                const src = img.local_path || img.url || '';
                if (!src) return '';
                return `<img src="${escapeHtml(src)}" alt="">`;
            }).join('');
        } catch (err) {
            thumbs.hidden = true;
        }
    }

    function frameSrc(rel) {
        if (!rel) return '';
        return rel.startsWith('/') ? rel : `/${rel}`;
    }

    function renderSegments(segments) {
        if (!segmentTimeline) return;
        if (!Array.isArray(segments) || !segments.length) {
            segmentTimeline.hidden = true;
            segmentTimeline.innerHTML = '';
            return;
        }
        segmentTimeline.hidden = false;
        segmentTimeline.innerHTML = segments.map((seg, i) => {
            const start = Number(seg.start_sec || 0).toFixed(1);
            const end = Number(seg.end_sec || 0).toFixed(1);
            const role = seg.story_role || seg.role;
            const options = Object.entries(roleNames).map(([key, name]) =>
                '<option value="' + key + '"' + (key === role ? ' selected' : '') + '>' + name + '</option>').join('');
            const img = frameSrc(seg.keyframe_rel);
            const thumb = img
                ? `<img src="${escapeHtml(img)}" alt="">`
                : '<div class="seg-ph"></div>';
            const speech = escapeHtml(seg.speech_text || seg.transcript || '（无口播）');
            const intent = escapeHtml(seg.visual_intent || seg.content_description || '（未识别画面）');
            const query = seg.visual_query
                ? `<p class="seg-line"><strong>找图</strong> ${escapeHtml(seg.visual_query)}</p>`
                : '';
            const onScreen = seg.on_screen_text
                ? `<p class="seg-screen">屏上字：${escapeHtml(seg.on_screen_text)}</p>`
                : '';
            const noThumb = img ? '' : ' no-thumb';
            const thumbBlock = img ? thumb : '';
            return `<li class="seg-card${noThumb}">
                ${thumbBlock}
                <div>
                    <div class="seg-head">${i + 1}.
                    <select aria-label="第${i + 1}段作用" data-role="${Number(seg.index)}">${options}</select>
                    <button type="button" data-seek="${start}" ${currentJob.video_url ? '' : 'disabled'}>${start}–${end}s</button>
                    <span class="hint">${escapeHtml(seg.story_reason)}</span></div>
                    <p class="seg-line"><strong>建议制作</strong> ${escapeHtml(seg.production_hint)}</p>
                    <p class="seg-line"><strong>参考口播</strong> ${speech}</p>
                    <p class="seg-line"><strong>画面</strong> ${intent}</p>
                    ${query}
                    ${onScreen}
                </div>
            </li>`;
        }).join('');
    }

    async function request(path, body, method = 'POST') {
        const res = await fetch('/api/viral-ref/jobs/' + path, {
            method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(apiDetail(data) || '操作失败');
        return data;
    }

    async function analyzeJob(id, vision = false, resume = true) {
        try {
            const job = await request('start', {job_id: id, vision, resume});
            if (selectedId === id) showDetail(job);
            setStatus('');
        } catch (err) {
            setStatus(err.message, true);
        }
    }

    byId('refSearch').addEventListener('input', renderJobList);
    byId('resumeBtn').onclick = () => {
        if (!currentJob.blueprint || confirm('继续拆解成功后会替换已有标注，是否继续？')) analyzeJob(selectedId);
    };
    byId('visionBtn').onclick = () => {
        const count = currentJob.can_resume ? currentJob.resume_frames : currentJob.blueprint.segments.filter(s => s.keyframe_rel).length;
        if (confirm('将向配置的视觉模型发送待分析的关键帧（本次共约 ' + count + ' 张），可能产生费用。完成后会替换已有标注，继续吗？')) {
            analyzeJob(selectedId, true);
        }
    };
    byId('cancelBtn').onclick = async () => {
        const id = selectedId;
        try {
            const result = await request(id + '/cancel', {});
            if (selectedId === id) showDetail(result);
        } catch (err) { setStatus(err.message, true); }
    };
    detailContent.addEventListener('click', e => {
        const button = e.target.closest('[data-seek]');
        if (!button || detailVideo.hidden) return;
        detailVideo.currentTime = Number(button.dataset.seek);
        detailVideo.scrollIntoView({block: 'center'});
        detailVideo.play().catch(() => setStatus('请点击播放器开始播放', true));
    });
    segmentTimeline.addEventListener('change', async e => {
        const input = e.target.closest('[data-role]');
        if (!input) return;
        const id = selectedId;
        input.disabled = true;
        try {
            const result = await request(id, {segments: [{index: Number(input.dataset.role), role: input.value}]}, 'PATCH');
            if (id === selectedId) showDetail(result);
        } catch (err) {
            setStatus(err.message, true);
            if (id === selectedId) showDetail(currentJob);
        }
    });
    window.addEventListener('message', event => {
        if (event.origin === location.origin && event.data?.type === 'ainews-tab-visibility' && !event.data.active) detailVideo.pause();
    });

    function setSourceTab(tab) {
        const isVideo = tab === 'video';
        if (tabVideoBtn) tabVideoBtn.classList.toggle('active', isVideo);
        if (tabScriptBtn) tabScriptBtn.classList.toggle('active', !isVideo);
        if (uploadForm) uploadForm.hidden = !isVideo;
        if (scriptForm) scriptForm.hidden = isVideo;
    }

    tabVideoBtn?.addEventListener('click', () => setSourceTab('video'));
    tabScriptBtn?.addEventListener('click', () => setSourceTab('script'));

    scriptForm?.addEventListener('submit', async (e) => {
        e.preventDefault();
        const text = (document.getElementById('scriptText')?.value || '').trim();
        if (!text) {
            setStatus('请粘贴文案', true);
            return;
        }
        if (scriptBtn) scriptBtn.disabled = true;
        setStatus('正在拆解文案…');
        const payload = {
            text,
            source_platform: document.getElementById('scriptPlatformSelect')?.value || 'other',
        };
        const title = document.getElementById('scriptTitleInput')?.value.trim();
        if (title) payload.title = title;
        try {
            const res = await fetch('/api/viral-ref/jobs/from-script', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const body = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(body.detail || '拆解失败');
            }
            selectedId = body.id;
            await fetchJobs();
            showDetail(body);
            setStatus('文案拆解完成');
            const box = document.getElementById('scriptText');
            if (box) box.value = '';
        } catch (err) {
            setStatus(err.message || '拆解失败', true);
        } finally {
            if (scriptBtn) scriptBtn.disabled = false;
        }
    });

    uploadForm.addEventListener('submit', async (e) => {
        e.preventDefault();
        const fileInput = document.getElementById('videoFile');
        const file = fileInput.files && fileInput.files[0];
        if (!file) {
            setStatus('请选择视频文件', true);
            return;
        }
        uploadBtn.disabled = true;
        setStatus('上传中…');
        const fd = new FormData();
        fd.append('video', file);
        fd.append('reuse', 'true');
        const title = document.getElementById('titleInput').value.trim();
        if (title) fd.append('title', title);
        fd.append('source_platform', document.getElementById('platformSelect').value);
        try {
            const res = await fetch('/api/viral-ref/jobs/upload', { method: 'POST', body: fd });
            const body = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(body.detail || '上传失败');
            }
            selectedId = body.id;
            await fetchJobs();
            if (body.status === 'uploaded') await analyzeJob(body.id);
            else { setStatus('已找到同一参考片'); await selectJob(body.id); }
            fileInput.value = '';
        } catch (err) {
            setStatus(err.message || '上传失败', true);
        } finally {
            uploadBtn.disabled = false;
        }
    });

    document.getElementById('articleSearchBtn')?.addEventListener('click', () => {
        loadArticlePicks((document.getElementById('articleSearch')?.value || '').trim());
    });
    document.getElementById('articleSearch')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            loadArticlePicks((e.target.value || '').trim());
        }
    });
    document.getElementById('matchAssetsBtn')?.addEventListener('click', () => {
        matchAssetsForPicked().catch((err) => setStatus(err.message || '配图失败', true));
    });

    analyzeBtn.addEventListener('click', () => {
        if (selectedId && ((!currentJob.blueprint && !currentJob.can_resume) ||
                confirm('从头拆解将清除断点，完成后会替换已有标注，是否继续？'))) analyzeJob(selectedId, false, false);
    });

    if (deleteBtn) {
        deleteBtn.addEventListener('click', async () => {
            if (!selectedId) return;
            if (!window.confirm('删除此拆解任务？源文件会从本机移除。')) return;
            const res = await fetch(`/api/viral-ref/jobs/${encodeURIComponent(selectedId)}`, { method: 'DELETE' });
            if (!res.ok) {
                setStatus('删除失败', true);
                return;
            }
            clearTimeout(poll);
            detailVideo.pause();
            selectedId = null;
            detailEmpty.hidden = false;
            detailContent.hidden = true;
            await fetchJobs();
            setStatus('已删除');
        });
    }

    refreshListBtn.addEventListener('click', () => {
        fetchJobs().catch(() => setStatus('刷新失败', true));
    });

    const params = new URLSearchParams(window.location.search);
    const initialJob = params.get('job');
    fetchJobs()
        .then(() => {
            if (initialJob) return selectJob(initialJob);
        })
        .catch(() => {});
})();
