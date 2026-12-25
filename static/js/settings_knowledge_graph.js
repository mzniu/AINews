(function () {
    const capInput = document.getElementById("kgDailyCap");
    const statusText = document.getElementById("kgCapStatus");
    const statusBar = document.getElementById("kgCapStatusBar");
    const saveBtn = document.getElementById("kgCapSaveBtn");
    if (!capInput || !saveBtn) return;

    function setBar(text) {
        statusBar.textContent = text || "";
    }

    async function readJson(response) {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = data.detail;
            throw new Error(typeof detail === "string" ? detail : "保存失败");
        }
        return data;
    }

    function showStatus(data) {
        capInput.value = String(data.daily_extract_cap ?? 40);
        const state = data.enabled ? "已开启" : "未开启";
        statusText.textContent =
            state +
            " · 今日 " +
            data.done_today +
            "/" +
            data.daily_extract_cap +
            " · 待处理 " +
            data.pending;
    }

    async function loadKnowledgeGraphSettings() {
        setBar("");
        try {
            showStatus(await readJson(await fetch("/api/knowledge-graph/status")));
        } catch (error) {
            setBar(error.message);
        }
    }

    saveBtn.addEventListener("click", async () => {
        const cap = Number(capInput.value);
        if (!Number.isInteger(cap) || cap < 1 || cap > 500) {
            setBar("每日抽取上限请填 1 到 500 的整数");
            return;
        }
        saveBtn.disabled = true;
        try {
            const data = await readJson(
                await fetch("/api/knowledge-graph/settings", {
                    method: "PUT",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ daily_extract_cap: cap }),
                })
            );
            showStatus(data);
            setBar("已保存");
        } catch (error) {
            setBar(error.message);
        } finally {
            saveBtn.disabled = false;
        }
    });

    window.loadKnowledgeGraphSettings = loadKnowledgeGraphSettings;
})();
