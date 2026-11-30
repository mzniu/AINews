const API_BASE = '/api/digital-human';

const state = {
    avatar: null,
    audio: null,
    taskId: null,
    timer: null,
};

const avatarInput = document.getElementById('avatarInput');
const avatarImageInput = document.getElementById('avatarImageInput');
const audioInput = document.getElementById('audioInput');
const avatarName = document.getElementById('avatarName');
const avatarImageName = document.getElementById('avatarImageName');
const audioName = document.getElementById('audioName');
const avatarSelect = document.getElementById('avatarSelect');
const audioSelect = document.getElementById('audioSelect');
const modeSelect = document.getElementById('modeSelect');
const engineSelect = document.getElementById('engineSelect');
const engineSeg = document.getElementById('engineSeg');
const imageUploadBox = document.getElementById('imageUploadBox');
const videoUploadBox = document.getElementById('videoUploadBox');
const engineHint = document.getElementById('engineHint');
const uploadStatus = document.getElementById('uploadStatus');
const generateBtn = document.getElementById('generateBtn');
const progressCard = document.getElementById('progressCard');
const progressText = document.getElementById('progressText');
const progressPercent = document.getElementById('progressPercent');
const progressFill = document.getElementById('progressFill');
const resultVideo = document.getElementById('resultVideo');
const previewEmpty = document.getElementById('previewEmpty');
const resultActions = document.getElementById('resultActions');
const downloadLink = document.getElementById('downloadLink');

const ENGINE_HINTS = {
    auto: '自动选择可用的最佳引擎（EchoMimic V2 → MuseTalk → Wav2Lip）',
    echomimic: '只需上传一张正脸半身图片，EchoMimic V2 用扩散模型驱动口型与动作',
    musetalk: '上传一段人物视频作为形象，MuseTalk 1.5 进行高质量唇形同步',
    wav2lip: '上传一段人物视频作为形象，Wav2Lip 进行唇形同步（兜底方案）',
};

function updateEngineUI(engine) {
    engineSeg.querySelectorAll('.engine-seg-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.engine === engine);
    });
    engineSelect.value = engine;

    const isEchoMimic = engine === 'echomimic';
    imageUploadBox.style.display = isEchoMimic ? '' : 'none';
    videoUploadBox.style.display = isEchoMimic ? 'none' : '';

    engineHint.textContent = ENGINE_HINTS[engine] || '';

    const modeRow = document.getElementById('modeRow');
    if (modeRow) {
        if (isEchoMimic) {
            modeRow.style.display = 'none';
            modeSelect.value = 'ai';
        } else {
            modeRow.style.display = '';
        }
    }
    syncEngineSelectState();
}

engineSeg.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-engine]');
    if (!btn) return;
    updateEngineUI(btn.dataset.engine);
});

function setStatus(message, type = '') {
    uploadStatus.innerHTML = message ? `<div class="${type}">${message}</div>` : '';
}

function setProgress(task) {
    const progress = Math.max(0, Math.min(100, Number(task.progress || 0)));
    progressCard.classList.remove('hidden');
    progressText.textContent = task.message || task.status || '处理中';
    progressPercent.textContent = `${progress}%`;
    progressFill.style.width = `${progress}%`;
}

function syncEngineSelectState() {
    const isAiMode = (modeSelect.value || 'fast') === 'ai';
    engineSelect.disabled = !isAiMode;
}

async function requestJson(url, options = {}) {
    const response = await fetch(url, options);
    let payload = null;
    try {
        payload = await response.json();
    } catch (error) {
        payload = { detail: await response.text() };
    }
    if (!response.ok || payload.success === false) {
        throw new Error(payload.detail || payload.message || '请求失败');
    }
    return payload;
}

async function uploadFile(file, endpoint) {
    const formData = new FormData();
    formData.append('file', file);
    return requestJson(`${API_BASE}/${endpoint}`, {
        method: 'POST',
        body: formData,
    });
}

async function refreshAvatars(selectedPath = '') {
    const payload = await requestJson(`${API_BASE}/avatars`);
    avatarSelect.innerHTML = '';
    if (!payload.avatars.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = '请先上传形象视频';
        avatarSelect.appendChild(option);
        return;
    }

    for (const avatar of payload.avatars) {
        const option = document.createElement('option');
        option.value = avatar.url || avatar.path;
        option.textContent = `${avatar.label || avatar.name}${avatar.duration ? ` · ${avatar.duration}s` : ''}`;
        avatarSelect.appendChild(option);
    }

    if (selectedPath) {
        avatarSelect.value = selectedPath;
    }
}

async function refreshAudio(selectedUrl = '') {
    const payload = await requestJson(`${API_BASE}/audio`);
    audioSelect.innerHTML = '';
    if (!payload.audio || !payload.audio.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = '请先上传驱动音频';
        audioSelect.appendChild(option);
        return;
    }

    for (const audio of payload.audio) {
        const option = document.createElement('option');
        option.value = audio.url;
        option.textContent = `${audio.label || audio.name}${audio.duration ? ` · ${audio.duration}s` : ''}`;
        audioSelect.appendChild(option);
    }

    if (selectedUrl) {
        audioSelect.value = selectedUrl;
    }
}

avatarInput.addEventListener('change', async () => {
    const file = avatarInput.files && avatarInput.files[0];
    if (!file) return;
    avatarName.textContent = file.name;
    setStatus('正在上传形象视频...');
    avatarInput.disabled = true;
    try {
        const payload = await uploadFile(file, 'upload-avatar');
        state.avatar = payload.file;
        setStatus(`形象视频上传成功：${payload.file.filename}`, 'ok');
        await refreshAvatars(payload.file.url);
    } catch (error) {
        setStatus(error.message, 'error');
    } finally {
        avatarInput.disabled = false;
    }
});

avatarImageInput.addEventListener('change', async () => {
    const file = avatarImageInput.files && avatarImageInput.files[0];
    if (!file) return;
    avatarImageName.textContent = file.name;
    setStatus('正在上传形象图片...');
    avatarImageInput.disabled = true;
    try {
        const payload = await uploadFile(file, 'upload-avatar');
        state.avatar = payload.file;
        setStatus(`形象图片上传成功：${payload.file.filename}`, 'ok');
        await refreshAvatars(payload.file.url);
    } catch (error) {
        setStatus(error.message, 'error');
    } finally {
        avatarImageInput.disabled = false;
    }
});

audioInput.addEventListener('change', async () => {
    const file = audioInput.files && audioInput.files[0];
    if (!file) return;
    audioName.textContent = file.name;
    setStatus('正在上传驱动音频...');
    audioInput.disabled = true;
    try {
        const payload = await uploadFile(file, 'upload-audio');
        state.audio = payload.file;
        setStatus(`驱动音频上传成功：${payload.file.filename}`, 'ok');
        await refreshAudio(payload.file.url);
    } catch (error) {
        setStatus(error.message, 'error');
    } finally {
        audioInput.disabled = false;
    }
});

const voiceKind = document.getElementById('voiceKind');
const presetVoice = document.getElementById('presetVoice');
const presetVoiceRow = document.getElementById('presetVoiceRow');
const profileName = document.getElementById('profileName');
const saveProfileBtn = document.getElementById('saveProfileBtn');
const cancelProfileBtn = document.getElementById('cancelProfileBtn');
const savedProfiles = document.getElementById('savedProfiles');
let editingId = '';
let pendingHostDelete = '';
let savedRows = [];
let profileListToken = 0;

const PROFILE_STATUS = {
    untested: '未试听',
    testing: '正在试听',
    passed: '试听已通过',
    failed: '试听未通过',
};

function syncVoiceKind() {
    const clone = voiceKind.value === 'clone';
    presetVoiceRow.hidden = clone;
}

voiceKind.addEventListener('change', syncVoiceKind);
syncVoiceKind();

function avatarKindOf(path) {
    const ext = String(path || '').split('.').pop().toLowerCase().split('?')[0];
    return ['jpg', 'jpeg', 'png', 'webp', 'bmp'].includes(ext) ? 'image' : 'video';
}

function escapeHtml(value) {
    return String(value || '').replace(/[&<>"']/g, (ch) => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[ch]));
}

function shortError(value) {
    const cleaned = String(value || '').split('\n')[0].replace(/https?:\/\/\S+/g, '').trim();
    return cleaned.length > 80 ? cleaned.slice(0, 80) + '…' : cleaned;
}

function ensureOption(select, value, label) {
    if (!select || !value) return;
    if (![...select.options].some((option) => option.value === value)) {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = label;
        select.appendChild(option);
    }
    select.value = value;
}

function profileBody() {
    const voiceOnly = document.getElementById('voiceOnlyToggle');
    const onlyVoice = Boolean(voiceOnly && voiceOnly.checked);
    const avatarPath = avatarSelect.value || (state.avatar && state.avatar.url);
    return {
        onlyVoice,
        avatarPath,
        body: {
            name: profileName.value.trim() || (onlyVoice ? '配音方案' : '出镜方案'),
            avatar_kind: onlyVoice ? 'none' : avatarKindOf(avatarPath),
            avatar_path: onlyVoice ? '' : avatarPath,
            voice_kind: voiceKind.value,
            reference_audio_path: voiceKind.value === 'clone' ? (audioSelect.value || (state.audio && state.audio.url) || '') : '',
            preset_voice_id: presetVoice.value,
            engine: onlyVoice ? 'voice' : (engineSelect.value || 'auto'),
            mode: modeSelect.value || 'ai',
            use_super_resolution: document.getElementById('superResolutionToggle').checked,
            use_action_generalization: document.getElementById('actionToggle').checked,
            batch_size: Number(document.getElementById('batchSizeInput').value || 4),
            likeness_authorized: document.getElementById('likenessAuthorizedToggle').checked,
        },
    };
}

function clearEditing() {
    editingId = '';
    saveProfileBtn.textContent = '保存并试听';
    cancelProfileBtn.hidden = true;
    profileName.value = '';
    const voiceOnly = document.getElementById('voiceOnlyToggle');
    if (voiceOnly) voiceOnly.checked = false;
    const likenessAuthorized = document.getElementById('likenessAuthorizedToggle');
    if (likenessAuthorized) likenessAuthorized.checked = false;
}

function fillProfile(row) {
    editingId = row.id;
    saveProfileBtn.textContent = '保存修改并试听';
    cancelProfileBtn.hidden = false;
    profileName.value = row.name || '';
    const onlyVoice = row.avatar_kind === 'none' || row.engine === 'voice';
    const voiceOnly = document.getElementById('voiceOnlyToggle');
    if (voiceOnly) voiceOnly.checked = onlyVoice;
    voiceKind.value = row.voice_kind || 'preset';
    syncVoiceKind();
    if (row.preset_voice_id) presetVoice.value = row.preset_voice_id;
    const likenessAuthorized = document.getElementById('likenessAuthorizedToggle');
    if (likenessAuthorized) likenessAuthorized.checked = Boolean(row.likeness_authorized);
    modeSelect.value = row.mode || 'ai';
    document.getElementById('superResolutionToggle').checked = Boolean(row.use_super_resolution);
    document.getElementById('actionToggle').checked = Boolean(row.use_action_generalization);
    document.getElementById('batchSizeInput').value = row.batch_size || 4;
    updateEngineUI(onlyVoice ? 'auto' : (row.engine === 'voice' ? 'auto' : (row.engine || 'auto')));
    if (row.avatar_path) ensureOption(avatarSelect, row.avatar_path, '当前形象');
    if (row.reference_audio_path) ensureOption(audioSelect, row.reference_audio_path, '当前参考音');
    saveProfileBtn.scrollIntoView({ block: 'nearest' });
}

async function refreshProfiles() {
    const token = ++profileListToken;
    const payload = await requestJson(`${API_BASE}/profiles`);
    if (token !== profileListToken) return;
    savedRows = payload.profiles || [];
    if (!savedRows.length) {
        savedProfiles.innerHTML = '<p>还没有主播。保存并试听通过后，自媒体 Agent 里可以选用。只配音的方案用于不出镜。</p>';
        return;
    }
    savedProfiles.innerHTML = savedRows.map((row) => {
        const status = PROFILE_STATUS[row.test_status] || row.test_status || '未试听';
        const kind = row.avatar_kind === 'none' ? '只配音' : (row.avatar_kind === 'image' ? '出镜 · 图片' : '出镜 · 视频');
        const voice = row.voice_kind === 'clone' ? '克隆声音' : '预置音色';
        const sample = row.test_status === 'passed' && row.sample_video_path
            ? `<a href="${escapeHtml(row.sample_video_path)}">看试听</a>`
            : (row.test_status === 'passed' && row.sample_audio_path
                ? `<a href="${escapeHtml(row.sample_audio_path)}">听试听</a>`
                : '');
        const reason = row.test_status === 'failed' && row.error
            ? `<span class="host-error">${escapeHtml(shortError(row.error))}</span>`
            : '';
        const confirming = pendingHostDelete === row.id;
        return `<article class="host-card">
            <strong>${escapeHtml(row.name || '未命名方案')}</strong>
            <div class="host-actions">
                <button type="button" class="btn btn-outline host-edit" data-id="${escapeHtml(row.id)}">修改</button>
                <button type="button" class="btn host-delete${confirming ? ' is-confirm' : ''}" data-id="${escapeHtml(row.id)}">${confirming ? '确认删除' : '删除'}</button>
            </div>
            <small>${escapeHtml(kind)} · ${escapeHtml(voice)} · ${escapeHtml(status)}${sample ? ' · ' + sample : ''}</small>
            ${reason}
        </article>`;
    }).join('');
    savedProfiles.querySelectorAll('.host-edit').forEach((button) => {
        button.addEventListener('click', () => {
            pendingHostDelete = '';
            const row = savedRows.find((item) => item.id === button.dataset.id);
            if (row) fillProfile(row);
            refreshProfiles().catch(() => {});
        });
    });
    savedProfiles.querySelectorAll('.host-delete').forEach((button) => {
        button.addEventListener('click', () => {
            removeProfile(button.dataset.id).catch((error) => setStatus(error.message, 'error'));
        });
    });
}

async function removeProfile(id) {
    if (pendingHostDelete !== id) {
        pendingHostDelete = id;
        await refreshProfiles();
        return;
    }
    pendingHostDelete = '';
    await requestJson(`${API_BASE}/profiles/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (editingId === id) clearEditing();
    setStatus('已删除这份主播方案', 'ok');
    await refreshProfiles();
}

cancelProfileBtn.addEventListener('click', clearEditing);

saveProfileBtn.addEventListener('click', async () => {
    const voiceOnly = document.getElementById('voiceOnlyToggle');
    const onlyVoice = Boolean(voiceOnly && voiceOnly.checked);
    const avatarPath = avatarSelect.value || (state.avatar && state.avatar.url);
    if (!onlyVoice && !avatarPath) {
        setStatus('请先上传或选择形象', 'error');
        return;
    }
    if (voiceKind.value === 'clone' && !(audioSelect.value || (state.audio && state.audio.url))) {
        setStatus('克隆声音需要先上传一段参考音频', 'error');
        return;
    }
    const draft = profileBody();
    saveProfileBtn.disabled = true;
    setStatus(editingId ? '正在保存修改并试听' : '正在保存并试听');
    try {
        const saved = await requestJson(editingId ? `${API_BASE}/profiles/${editingId}` : `${API_BASE}/profiles`, {
            method: editingId ? 'PATCH' : 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(draft.body),
        });
        const tested = await requestJson(`${API_BASE}/profiles/${saved.profile.id}/test`, { method: 'POST' });
        const profile = tested.profile || {};
        if (profile.test_status === 'passed') {
            setStatus(onlyVoice
                ? '配音试听已通过。自媒体 Agent 不出镜时可以选择这份方案'
                : '试听已通过，回到自媒体 Agent 可以选择这份方案', 'ok');
            if (profile.sample_video_path) showResult(profile.sample_video_path);
            clearEditing();
        } else {
            setStatus(shortError(profile.error) || '试听未通过', 'error');
        }
        await refreshProfiles();
    } catch (error) {
        setStatus(error.message, 'error');
        refreshProfiles().catch(() => {});
    } finally {
        saveProfileBtn.disabled = false;
    }
});

generateBtn.addEventListener('click', async () => {
    const avatarPath = avatarSelect.value || (state.avatar && state.avatar.url);
    const audioPath = audioSelect.value || (state.audio && state.audio.url);
    if (!avatarPath) {
        setStatus('请先上传或选择形象视频', 'error');
        return;
    }
    if (!audioPath) {
        setStatus('请先上传驱动音频', 'error');
        return;
    }

    generateBtn.disabled = true;
    resultActions.classList.add('hidden');
    resultVideo.style.display = 'none';
    previewEmpty.style.display = 'block';
    setProgress({ progress: 0, message: '正在创建任务' });

    try {
        const payload = await requestJson(`${API_BASE}/generate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                avatar_video: avatarPath,
                audio_file: audioPath,
                mode: modeSelect.value || 'fast',
                engine: engineSelect.value || 'auto',
                use_super_resolution: document.getElementById('superResolutionToggle').checked,
                use_action_generalization: document.getElementById('actionToggle').checked,
                batch_size: Number(document.getElementById('batchSizeInput').value || 4),
            }),
        });
        state.taskId = payload.task.task_id;
        pollProgress();
        state.timer = window.setInterval(pollProgress, 1800);
    } catch (error) {
        setStatus(error.message, 'error');
        generateBtn.disabled = false;
    }
});

async function pollProgress() {
    if (!state.taskId) return;
    try {
        const payload = await requestJson(`${API_BASE}/progress/${state.taskId}`);
        const task = payload.task;
        setProgress(task);
        if (task.status === 'done') {
            stopPolling();
            showResult(task.output_url);
            setStatus('数字人视频生成完成', 'ok');
            generateBtn.disabled = false;
        } else if (task.status === 'failed') {
            stopPolling();
            setStatus(task.error || '数字人视频生成失败', 'error');
            generateBtn.disabled = false;
        }
    } catch (error) {
        stopPolling();
        setStatus(error.message, 'error');
        generateBtn.disabled = false;
    }
}

function stopPolling() {
    if (state.timer) {
        window.clearInterval(state.timer);
        state.timer = null;
    }
}

function showResult(url) {
    if (!url) return;
    previewEmpty.style.display = 'none';
    resultVideo.src = url;
    resultVideo.style.display = 'block';
    downloadLink.href = url;
    resultActions.classList.remove('hidden');
}

document.getElementById('refreshAvatarsBtn').addEventListener('click', async () => {
    try {
        await refreshAvatars(avatarSelect.value);
        setStatus('形象库已刷新', 'ok');
    } catch (error) {
        setStatus(error.message, 'error');
    }
});

document.getElementById('copyLinkBtn').addEventListener('click', async () => {
    const href = downloadLink.href;
    if (!href || href.endsWith('#')) return;
    try {
        await navigator.clipboard.writeText(href);
        setStatus('视频地址已复制', 'ok');
    } catch (error) {
        setStatus('复制失败，请直接使用下载按钮', 'error');
    }
});

modeSelect.addEventListener('change', syncEngineSelectState);

async function refreshEngineStatus() {
    const badge = document.getElementById('engineStatusBadge');
    if (!badge) return;
    try {
        const payload = await requestJson(`${API_BASE}/engine-status`);
        const em = payload.engines.echomimic;
        const mt = payload.engines.musetalk;
        const wl = payload.engines.wav2lip;
        if (em && em.available) {
            badge.textContent = '✓ EchoMimic V2 就绪';
            badge.style.color = '#22c55e';
        } else if (mt.available) {
            badge.textContent = '✓ MuseTalk 就绪';
            badge.style.color = '#22c55e';
        } else if (wl.available) {
            badge.textContent = '⚠ 仅 Wav2Lip 可用';
            badge.style.color = '#f59e0b';
        } else {
            badge.textContent = '✗ AI 引擎不可用 · 去模型配置下载';
            badge.style.color = '#ef4444';
            badge.style.cursor = 'pointer';
            badge.onclick = () => {
                const href = '/settings';
                if (window.parent && window.parent !== window) {
                    window.parent.postMessage({ type: 'ainews-open', href }, window.location.origin);
                    return;
                }
                window.location.href = href;
            };
            return;
        }
        badge.style.cursor = '';
        badge.onclick = null;
    } catch {
        // ignore
    }
}

Promise.all([
    refreshProfiles(),
    refreshAvatars().catch((error) => setStatus(error.message, 'error')),
    refreshAudio().catch(() => {}),
]).then(() => {
    const requested = new URLSearchParams(location.search).get('profile');
    const row = requested && savedRows.find((item) => item.id === requested);
    if (row) fillProfile(row);
}).catch((error) => setStatus(error.message, 'error'));
updateEngineUI('auto');
refreshEngineStatus();