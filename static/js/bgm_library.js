(function () {
    const TOPICS = {
        release: '新品与突破',
        research: '技术与实测',
        market: '商业与市场',
        risk: '风险与监管',
        people: '人物与教程',
        general: '综合资讯',
    };
    let tracks = [];
    let activeAudio = null;
    let pageActive = true;

    const $ = (id) => document.getElementById(id);
    const esc = (value) => String(value ?? '')
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    const formatSize = (bytes) => {
        const size = Number(bytes || 0);
        if (!size) return '';
        if (size < 1024 * 1024) return `${Math.round(size / 1024)} KB`;
        return `${(size / 1024 / 1024).toFixed(1)} MB`;
    };
    const formatTime = (seconds) => {
        if (!Number.isFinite(seconds)) return '0:00';
        const total = Math.max(0, Math.round(seconds));
        return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
    };
    const wave = () => Array.from({ length: 28 }, (_, index) => `<i style="--h:${10 + ((index * 17) % 22)}px"></i>`).join('');

    function filteredTracks() {
        const query = ($('searchInput').value || '').trim().toLowerCase();
        const topic = $('topicFilter').value;
        const source = $('sourceFilter').value;
        return tracks.filter((track) => {
            if (topic && track.topic !== topic) return false;
            if (source && track.source !== source) return false;
            if (!query) return true;
            return `${track.name} ${track.filename} ${track.topic_label}`.toLowerCase().includes(query);
        });
    }

    function renderStats() {
        $('statTotal').textContent = tracks.length;
        $('statEnabled').textContent = tracks.filter((track) => track.enabled).length;
        $('statBuiltin').textContent = tracks.filter((track) => track.source === 'builtin').length;
        $('statUser').textContent = tracks.filter((track) => track.source === 'user').length;
    }

    function render() {
        const visible = filteredTracks();
        $('resultHint').textContent = `显示 ${visible.length} / ${tracks.length} 首`;
        $('emptyState').hidden = visible.length !== 0;
        $('trackList').innerHTML = visible.map((track) => {
            const index = tracks.indexOf(track);
            const pills = [
                `<span class="track-pill">${esc(track.topic_label || TOPICS[track.topic] || '综合资讯')}</span>`,
                `<span class="track-pill ${track.source === 'user' ? 'user' : ''}">${track.source === 'user' ? '我的曲目' : '内置曲目'}</span>`,
                track.enabled ? '<span class="track-pill">自动配乐</span>' : '<span class="track-pill off">未加入自动配乐</span>',
            ].join('');
            return `<article class="track-card" data-index="${index}">
                <button class="track-play" type="button" data-action="toggle" aria-label="试听 ${esc(track.name)}" aria-pressed="false">▶</button>
                <div class="track-main"><p class="track-name" title="${esc(track.name)}">${esc(track.name)}</p><p class="track-file" title="${esc(track.filename)}">${esc(track.filename)}${track.size ? ` · ${formatSize(track.size)}` : ''}</p></div>
                <div class="track-controls"><div class="track-meta">${pills}</div><div class="track-wave" aria-hidden="true">${wave()}</div><div class="track-progress"><span data-role="current">0:00</span><input data-role="seek" type="range" min="0" max="100" value="0" step="0.1" aria-label="调整 ${esc(track.name)} 的播放进度"><span data-role="duration">0:00</span></div></div>
                <div class="track-actions"><audio preload="metadata" src="${esc(track.url)}"></audio></div>
            </article>`;
        }).join('');
        bindAudioRows();
    }

    function stopActive() {
        if (!activeAudio) return;
        activeAudio.pause();
        activeAudio.closest('.track-card')?.classList.remove('is-playing');
        const button = activeAudio.closest('.track-card')?.querySelector('[data-action="toggle"]');
        if (button) {
            button.textContent = '▶';
            button.setAttribute('aria-label', `试听 ${activeAudio.closest('.track-card')?.querySelector('.track-name')?.textContent || ''}`);
            button.setAttribute('aria-pressed', 'false');
        }
        activeAudio = null;
    }

    function bindAudioRows() {
        $('trackList').querySelectorAll('.track-card').forEach((card) => {
            const audio = card.querySelector('audio');
            const button = card.querySelector('[data-action="toggle"]');
            const seek = card.querySelector('[data-role="seek"]');
            const current = card.querySelector('[data-role="current"]');
            const duration = card.querySelector('[data-role="duration"]');
            audio.addEventListener('loadedmetadata', () => {
                duration.textContent = formatTime(audio.duration);
            });
            audio.addEventListener('timeupdate', () => {
                if (audio.duration) seek.value = String((audio.currentTime / audio.duration) * 100);
                current.textContent = formatTime(audio.currentTime);
            });
            audio.addEventListener('ended', () => {
                card.classList.remove('is-playing');
                button.textContent = '▶';
                button.setAttribute('aria-pressed', 'false');
                button.setAttribute('aria-label', `试听 ${card.querySelector('.track-name')?.textContent || ''}`);
                if (activeAudio === audio) activeAudio = null;
            });
            button.addEventListener('click', () => {
                if (!audio.paused) {
                    audio.pause();
                    card.classList.remove('is-playing');
                    button.textContent = '▶';
                    button.setAttribute('aria-pressed', 'false');
                    button.setAttribute('aria-label', `试听 ${card.querySelector('.track-name')?.textContent || ''}`);
                    return;
                }
                stopActive();
                audio.play().then(() => {
                    if (!pageActive) {
                        audio.pause();
                        button.textContent = '▶';
                        return;
                    }
                    activeAudio = audio;
                    card.classList.add('is-playing');
                    button.textContent = '❚❚';
                    button.setAttribute('aria-pressed', 'true');
                    button.setAttribute('aria-label', `暂停 ${card.querySelector('.track-name')?.textContent || ''}`);
                }).catch(() => showStatus('浏览器无法播放这首音频，请检查文件。', true));
            });
            seek.addEventListener('input', () => {
                if (audio.duration) audio.currentTime = (Number(seek.value) / 100) * audio.duration;
            });
        });
    }

    function showStatus(message, error) {
        const node = $('statusMessage');
        node.textContent = message;
        node.classList.toggle('error', Boolean(error));
        node.hidden = false;
        window.clearTimeout(showStatus.timer);
        showStatus.timer = window.setTimeout(() => { node.hidden = true; }, 4200);
    }

    async function loadTracks() {
        $('resultHint').textContent = '正在读取曲库…';
        try {
            const response = await fetch('/api/bgm/library');
            const payload = await response.json();
            if (!response.ok || !payload.success) throw new Error(payload.detail || '读取失败');
            tracks = Array.isArray(payload.items) ? payload.items : [];
            renderStats();
            render();
        } catch (error) {
            showStatus(error.message || '读取 BGM 曲库失败。', true);
        }
    }

    function closeUpload() {
        $('uploadModal').hidden = true;
        $('uploadForm').reset();
        $('fileLabel').textContent = '拖入 MP3 文件，或点击选择';
        $('uploadError').hidden = true;
    }

    function setUploadFile(file) {
        if (!file) return;
        $('audioInput').files = (() => {
            const data = new DataTransfer();
            data.items.add(file);
            return data.files;
        })();
        $('fileLabel').textContent = file.name;
        if (!$('nameInput').value) $('nameInput').value = file.name.replace(/\.mp3$/i, '');
    }

    async function submitUpload(event) {
        event.preventDefault();
        const file = $('audioInput').files[0];
        const error = $('uploadError');
        error.hidden = true;
        if (!file) { error.textContent = '请选择一个 MP3 文件。'; error.hidden = false; return; }
        const form = new FormData();
        form.append('audio', file);
        form.append('name', $('nameInput').value.trim());
        form.append('topic', $('topicInput').value);
        form.append('enabled', $('enabledInput').checked ? 'true' : 'false');
        const button = $('submitUploadBtn');
        button.disabled = true;
        button.textContent = '上传中…';
        try {
            const response = await fetch('/api/bgm/library', { method: 'POST', body: form });
            const payload = await response.json();
            if (!response.ok || !payload.success) throw new Error(payload.detail || '上传失败');
            closeUpload();
            await loadTracks();
            showStatus('BGM 已加入曲库。');
        } catch (uploadError) {
            error.textContent = uploadError.message || '上传失败。';
            error.hidden = false;
        } finally {
            button.disabled = false;
            button.textContent = '上传并加入曲库';
        }
    }

    function bind() {
        window.addEventListener('message', (event) => {
            if (event.origin !== window.location.origin || event.data?.type !== 'ainews-tab-visibility') return;
            pageActive = Boolean(event.data.active);
            if (!pageActive) stopActive();
        });
        window.addEventListener('pagehide', stopActive);
        $('openUploadBtn').addEventListener('click', () => { $('uploadModal').hidden = false; $('audioInput').focus(); });
        document.querySelectorAll('[data-close-upload="1"]').forEach((node) => node.addEventListener('click', closeUpload));
        $('refreshBtn').addEventListener('click', loadTracks);
        ['searchInput', 'topicFilter', 'sourceFilter'].forEach((id) => $(id).addEventListener('input', render));
        $('uploadForm').addEventListener('submit', submitUpload);
        $('audioInput').addEventListener('change', () => setUploadFile($('audioInput').files[0]));
        const dropzone = $('dropzone');
        ['dragenter', 'dragover'].forEach((eventName) => dropzone.addEventListener(eventName, (event) => { event.preventDefault(); dropzone.classList.add('is-dragover'); }));
        ['dragleave', 'drop'].forEach((eventName) => dropzone.addEventListener(eventName, (event) => { event.preventDefault(); dropzone.classList.remove('is-dragover'); }));
        dropzone.addEventListener('drop', (event) => setUploadFile(event.dataTransfer.files[0]));
        document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !$('uploadModal').hidden) closeUpload(); });
    }

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => { bind(); loadTracks(); });
    else { bind(); loadTracks(); }
})();
