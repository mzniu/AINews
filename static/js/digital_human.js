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
const avatarLibrary = document.getElementById('avatarLibrary');
const audioLibrary = document.getElementById('audioLibrary');
const assetPreviewImage = document.getElementById('assetPreviewImage');
const assetPreviewVideo = document.getElementById('assetPreviewVideo');
const assetPreviewEmpty = document.getElementById('assetPreviewEmpty');
const assetPreviewCaption = document.getElementById('assetPreviewCaption');
const assetPreviewKind = document.getElementById('assetPreviewKind');
const imageEditToolbar = document.getElementById('imageEditToolbar');
const useSelectedAvatarBtn = document.getElementById('useSelectedAvatarBtn');
const replaceAvatarInput = document.getElementById('replaceAvatarInput');
let avatarRows = [];
let selectedAvatar = null;
let imageRotation = 0;
let imageFlipped = false;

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
    avatarRows = payload.avatars || [];
    avatarSelect.innerHTML = '';
    if (!avatarRows.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = '请先上传形象';
        avatarSelect.appendChild(option);
        avatarLibrary.innerHTML = '<div class="library-empty">还没有形象，上传图片或视频后会显示在这里。</div>';
        document.getElementById('avatarCount').textContent = '0 个资源';
        setAvatarPreview(null);
        return;
    }

    avatarSelect.add(new Option('请选择形象', ''));
    for (const avatar of avatarRows) {
        const option = document.createElement('option');
        option.value = avatar.url || avatar.path;
        option.textContent = `${avatar.label || avatar.name}${avatar.duration ? ` · ${avatar.duration}s` : ''}`;
        avatarSelect.appendChild(option);
    }

    document.getElementById('avatarCount').textContent = `${avatarRows.length} 个资源`;
    avatarLibrary.innerHTML = avatarRows.map((avatar, index) => {
        const url = avatar.url || avatar.path;
        const kind = avatar.media_type || avatarKindOf(url);
        const media = kind === 'image'
            ? `<img src="${escapeHtml(url)}" alt="" loading="lazy">`
            : `<video src="${escapeHtml(url)}" muted playsinline preload="metadata" tabindex="-1"></video>`;
        return `<button type="button" class="asset-card" data-avatar-index="${index}" aria-pressed="false">
            <span class="asset-thumb">${media}<span class="asset-type">${kind === 'image' ? '图片' : '视频'}</span></span>
            <span class="asset-card-name" title="${escapeHtml(avatar.label || avatar.name)}">${escapeHtml(avatar.label || avatar.name)}</span>
            <span class="asset-card-meta">${avatar.duration ? `${Number(avatar.duration).toFixed(1)} 秒 · ` : ''}${formatBytes(avatar.size_bytes)}</span>
        </button>`;
    }).join('');
    avatarLibrary.querySelectorAll('.asset-card').forEach((card) => card.addEventListener('click', () => {
        setAvatarPreview(avatarRows[Number(card.dataset.avatarIndex)]);
    }));
    avatarLibrary.querySelectorAll('.asset-thumb video').forEach((video) => {
        video.addEventListener('loadedmetadata', () => {
            if (Number.isFinite(video.duration) && video.duration > 0) {
                video.currentTime = Math.min(0.1, video.duration / 2);
            }
        }, { once: true });
    });
    const chosen = avatarRows.find((item) => (item.url || item.path) === (selectedPath || avatarSelect.value)) || avatarRows[0];
    setAvatarPreview(chosen);
}

async function refreshAudio(selectedUrl = '') {
    const payload = await requestJson(`${API_BASE}/audio`);
    const rows = payload.audio || [];
    audioSelect.innerHTML = '';
    audioLibrary.innerHTML = '';
    if (!rows.length) {
        const option = document.createElement('option');
        option.value = '';
        option.textContent = '请先上传驱动音频';
        audioSelect.appendChild(option);
        audioLibrary.innerHTML = '<div class="library-empty">上传后可直接在这里试听。</div>';
        document.getElementById('audioCount').textContent = '0 个音频';
        return;
    }

    audioSelect.add(new Option('请选择音频', ''));
    document.getElementById('audioCount').textContent = `${rows.length} 个音频`;
    for (const audio of rows) {
        const option = document.createElement('option');
        option.value = audio.url;
        option.textContent = `${audio.label || audio.name}${audio.duration ? ` · ${audio.duration}s` : ''}`;
        audioSelect.appendChild(option);
        const row = document.createElement('div');
        row.className = 'audio-asset-row';
        row.innerHTML = `<div class="audio-asset-name"><strong>${escapeHtml(audio.label || audio.name)}</strong><small>${audio.duration ? `${Number(audio.duration).toFixed(1)} 秒 · ` : ''}${formatBytes(audio.size_bytes)}</small></div><audio controls preload="none" src="${escapeHtml(audio.url)}" aria-label="试听 ${escapeHtml(audio.label || audio.name)}"></audio><button type="button" class="btn btn-outline audio-use">选用</button>`;
        row.querySelector('.audio-use').addEventListener('click', () => { audioSelect.value = audio.url; });
        audioLibrary.appendChild(row);
    }

    if (selectedUrl) {
        audioSelect.value = selectedUrl;
    }
}

function formatBytes(size) {
    const bytes = Number(size || 0);
    if (!bytes) return '大小未知';
    if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function setAvatarPreview(avatar) {
    selectedAvatar = avatar || null;
    imageRotation = 0;
    imageFlipped = false;
    assetPreviewImage.style.transform = '';
    avatarLibrary.querySelectorAll('.asset-card').forEach((card) => {
        const active = avatar && Number(card.dataset.avatarIndex) === avatarRows.indexOf(avatar);
        card.classList.toggle('selected', Boolean(active));
        card.setAttribute('aria-pressed', String(Boolean(active)));
    });
    if (!avatar) {
        assetPreviewImage.hidden = true;
        assetPreviewVideo.hidden = true;
        assetPreviewVideo.pause();
        assetPreviewEmpty.hidden = false;
        imageEditToolbar.hidden = true;
        useSelectedAvatarBtn.disabled = true;
        assetPreviewCaption.textContent = '选择形象库中的资源查看详情';
        assetPreviewKind.textContent = '未选择';
        return;
    }
    const url = avatar.url || avatar.path;
    const image = (avatar.media_type || avatarKindOf(url)) === 'image';
    assetPreviewImage.hidden = !image;
    assetPreviewVideo.hidden = image;
    assetPreviewEmpty.hidden = true;
    if (image) assetPreviewImage.src = url;
    else { assetPreviewVideo.pause(); assetPreviewVideo.src = url; assetPreviewVideo.load(); }
    imageEditToolbar.hidden = !image;
    useSelectedAvatarBtn.disabled = false;
    assetPreviewCaption.textContent = avatar.label || avatar.name || '未命名形象';
    assetPreviewKind.textContent = image ? '图片形象' : '视频形象';
    ensureOption(avatarSelect, url, avatar.label || avatar.name || '当前形象');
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

avatarSelect.addEventListener('change', () => {
    const avatar = avatarRows.find((item) => (item.url || item.path) === avatarSelect.value);
    if (avatar) setAvatarPreview(avatar);
});

useSelectedAvatarBtn.addEventListener('click', () => {
    if (!selectedAvatar) return;
    const url = selectedAvatar.url || selectedAvatar.path;
    ensureOption(avatarSelect, url, selectedAvatar.label || selectedAvatar.name || '当前形象');
    if ((selectedAvatar.media_type || avatarKindOf(url)) === 'image') updateEngineUI('echomimic');
    setStatus(`已选用形象：${selectedAvatar.label || selectedAvatar.name}`, 'ok');
});

replaceAvatarInput.addEventListener('change', async () => {
    const file = replaceAvatarInput.files && replaceAvatarInput.files[0];
    if (!file) return;
    replaceAvatarInput.disabled = true;
    setStatus('正在上传替换资源，原形象会保留…');
    try {
        const payload = await uploadFile(file, 'upload-avatar');
        state.avatar = payload.file;
        await refreshAvatars(payload.file.url);
        setStatus('新形象已加入资源库，原文件仍然保留。', 'ok');
    } catch (error) {
        setStatus(error.message, 'error');
    } finally {
        replaceAvatarInput.disabled = false;
        replaceAvatarInput.value = '';
    }
});

document.getElementById('rotateImageBtn').addEventListener('click', () => {
    imageRotation = (imageRotation + 90) % 360;
    assetPreviewImage.style.transform = `rotate(${imageRotation}deg) scaleX(${imageFlipped ? -1 : 1})`;
});

document.getElementById('flipImageBtn').addEventListener('click', () => {
    imageFlipped = !imageFlipped;
    assetPreviewImage.style.transform = `rotate(${imageRotation}deg) scaleX(${imageFlipped ? -1 : 1})`;
});

document.getElementById('saveEditedImageBtn').addEventListener('click', async (event) => {
    if (!selectedAvatar || (selectedAvatar.media_type || avatarKindOf(selectedAvatar.url || selectedAvatar.path)) !== 'image') return;
    const button = event.currentTarget;
    button.disabled = true;
    try {
        const image = new Image();
        image.src = selectedAvatar.url || selectedAvatar.path;
        await image.decode();
        const sideways = imageRotation % 180 !== 0;
        const canvas = document.createElement('canvas');
        canvas.width = sideways ? image.naturalHeight : image.naturalWidth;
        canvas.height = sideways ? image.naturalWidth : image.naturalHeight;
        const context = canvas.getContext('2d');
        context.translate(canvas.width / 2, canvas.height / 2);
        context.rotate(imageRotation * Math.PI / 180);
        context.scale(imageFlipped ? -1 : 1, 1);
        context.drawImage(image, -image.naturalWidth / 2, -image.naturalHeight / 2);
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error('图片导出失败');
        const original = (selectedAvatar.name || 'avatar').replace(/\.[^.]+$/, '');
        const edited = new File([blob], `${original}_edited.png`, { type: 'image/png' });
        const payload = await uploadFile(edited, 'upload-avatar');
        state.avatar = payload.file;
        await refreshAvatars(payload.file.url);
        setStatus('已将调整后的图片作为新形象保存，原图未修改。', 'ok');
    } catch (error) {
        setStatus(error.message || '图片调整保存失败', 'error');
    } finally {
        button.disabled = false;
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
