(function () {
    const select = document.getElementById('logFileSelect');
    const meta = document.getElementById('logMeta');
    const view = document.getElementById('logView');
    const empty = document.getElementById('logEmpty');
    const autoRefresh = document.getElementById('autoRefresh');
    let timer = null;

    function formatSize(bytes) {
        if (bytes < 1024) return bytes + ' B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
        return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
    }

    function formatTime(iso) {
        if (!iso) return '';
        try {
            return new Date(iso).toLocaleString();
        } catch (_) {
            return iso;
        }
    }

    async function loadFileList() {
        const res = await fetch('/api/system/logs');
        if (!res.ok) {
            throw new Error('无法加载日志列表');
        }
        return res.json();
    }

    async function loadTail(name) {
        const q = new URLSearchParams({ lines: '500' });
        if (name) q.set('name', name);
        const res = await fetch('/api/system/logs/tail?' + q.toString());
        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.detail || '读取日志失败');
        }
        return res.json();
    }

    function fillSelect(listData, selectedName) {
        const files = listData.files || [];
        select.innerHTML = '';
        if (!files.length) {
            select.disabled = true;
            empty.hidden = false;
            view.textContent = '';
            meta.textContent = listData.log_dir ? '目录：' + listData.log_dir : '';
            return null;
        }
        select.disabled = false;
        empty.hidden = true;
        files.forEach((row) => {
            const opt = document.createElement('option');
            opt.value = row.name;
            opt.textContent =
                row.name + ' · ' + formatSize(row.size_bytes) + ' · ' + formatTime(row.modified_at);
            select.appendChild(opt);
        });
        const pick =
            selectedName && files.some((f) => f.name === selectedName)
                ? selectedName
                : listData.default_file || files[0].name;
        select.value = pick;
        return pick;
    }

    async function refresh(preserveSelection) {
        try {
            const listData = await loadFileList();
            const name = fillSelect(listData, preserveSelection ? select.value : null);
            if (!name) return;
            const tail = await loadTail(name);
            view.textContent = tail.text || '（空文件）';
            meta.textContent =
                (tail.truncated ? '（仅显示末尾部分）' : '') +
                '路径：' +
                tail.path;
            view.scrollTop = view.scrollHeight;
        } catch (err) {
            view.textContent = '';
            meta.textContent = err.message || String(err);
        }
    }

    function resetTimer() {
        if (timer) clearInterval(timer);
        timer = null;
        if (autoRefresh.checked) {
            timer = setInterval(() => refresh(true), 5000);
        }
    }

    document.getElementById('refreshBtn').onclick = () => refresh(true);
    select.addEventListener('change', () => refresh(true));
    autoRefresh.addEventListener('change', resetTimer);

    refresh(false).then(resetTimer);
})();
