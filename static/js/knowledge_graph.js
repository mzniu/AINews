(function () {
    const statusEl = document.getElementById("kg-status");
    const resultsEl = document.getElementById("kg-results");
    const graphEl = document.getElementById("kg-graph");
    const edgesEl = document.getElementById("kg-edges");
    const candidatesEl = document.getElementById("kg-candidates");
    const searchEl = document.getElementById("kg-search");
    const proposedEl = document.getElementById("kg-show-proposed");
    let enabled = false;
    let centerId = "";
    let searchTimer = 0;

    function text(value) {
        return value == null ? "" : String(value);
    }

    async function readJson(response) {
        if (!response.ok) {
            throw new Error(await response.text());
        }
        return response.json();
    }

    async function refreshStatus() {
        const data = await readJson(await fetch("/api/knowledge-graph/status"));
        enabled = Boolean(data.enabled);
        statusEl.textContent = enabled
            ? "已开启 · 今日 " + data.done_today + "/" + data.daily_extract_cap + " · 待处理 " + data.pending
            : "图谱未开启";
        if (enabled) {
            await loadCandidates();
        }
    }

    async function runSearch() {
        if (!enabled) return;
        const q = searchEl.value.trim();
        const nodes = await readJson(
            await fetch("/api/knowledge-graph/nodes?q=" + encodeURIComponent(q))
        );
        resultsEl.replaceChildren();
        nodes.forEach((node) => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "kg-item";
            button.textContent = node.canonical_name + (node.subtype ? " · " + node.subtype : "");
            button.addEventListener("click", () => showNode(node.id));
            resultsEl.appendChild(button);
        });
    }

    function otherEnd(edge) {
        if (edge.src_id === centerId) {
            return { id: edge.dst_id, name: edge.dst_name };
        }
        return { id: edge.src_id, name: edge.src_name };
    }

    function drawGraph(detail, edges) {
        const seen = new Set();
        const neighbors = [];
        edges.forEach((edge) => {
            const other = otherEnd(edge);
            if (!other.id || other.id === centerId || seen.has(other.id)) return;
            seen.add(other.id);
            neighbors.push(other);
        });
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 800 440");
        svg.setAttribute("class", "kg-svg");
        const cx = 400;
        const cy = 210;
        neighbors.forEach((node, index) => {
            const angle = (Math.PI * 2 * index) / neighbors.length - Math.PI / 2;
            const x = cx + 160 * Math.cos(angle);
            const y = cy + 130 * Math.sin(angle);
            const line = document.createElementNS(svg.namespaceURI, "line");
            line.setAttribute("x1", String(cx));
            line.setAttribute("y1", String(cy));
            line.setAttribute("x2", String(x));
            line.setAttribute("y2", String(y));
            line.setAttribute("stroke", "currentColor");
            line.setAttribute("stroke-opacity", "0.35");
            svg.appendChild(line);
            const group = document.createElementNS(svg.namespaceURI, "g");
            group.setAttribute("class", "kg-node");
            group.addEventListener("click", () => showNode(node.id));
            const circle = document.createElementNS(svg.namespaceURI, "circle");
            circle.setAttribute("cx", String(x));
            circle.setAttribute("cy", String(y));
            circle.setAttribute("r", "28");
            circle.setAttribute("fill", "var(--color-brand-soft, #dbe7ff)");
            const label = document.createElementNS(svg.namespaceURI, "text");
            label.setAttribute("x", String(x));
            label.setAttribute("y", String(y + 46));
            label.setAttribute("text-anchor", "middle");
            label.textContent = node.name || node.id;
            group.append(circle, label);
            svg.appendChild(group);
        });
        const center = document.createElementNS(svg.namespaceURI, "g");
        const centerCircle = document.createElementNS(svg.namespaceURI, "circle");
        centerCircle.setAttribute("cx", String(cx));
        centerCircle.setAttribute("cy", String(cy));
        centerCircle.setAttribute("r", "36");
        centerCircle.setAttribute("fill", "var(--color-brand-vibrant, #2f6bff)");
        const centerLabel = document.createElementNS(svg.namespaceURI, "text");
        centerLabel.setAttribute("x", String(cx));
        centerLabel.setAttribute("y", String(cy + 4));
        centerLabel.setAttribute("text-anchor", "middle");
        centerLabel.setAttribute("fill", "#fff");
        centerLabel.textContent = detail.canonical_name || detail.id;
        center.append(centerCircle, centerLabel);
        svg.appendChild(center);
        graphEl.replaceChildren(svg);
    }

    function renderEdges(edges) {
        edgesEl.replaceChildren();
        edges.forEach((edge) => {
            const block = document.createElement("article");
            block.className = "kg-edge";
            const heading = document.createElement("strong");
            heading.textContent = edge.src_name + " " + edge.relation_label + " " + edge.dst_name;
            const props = document.createElement("p");
            props.className = "kg-muted";
            props.textContent = Object.entries(edge.props || {})
                .map(([key, value]) => key + ": " + text(value))
                .join(" · ");
            block.append(heading, props);
            (edge.evidence || []).forEach((item) => {
                const link = document.createElement("a");
                link.href = "/ingestion-library?article_id=" + encodeURIComponent(item.article_id);
                link.textContent = item.title || item.article_id;
                const span = document.createElement("blockquote");
                span.textContent = item.span || "";
                block.append(link, span);
            });
            const reject = document.createElement("button");
            reject.type = "button";
            reject.className = "btn btn-soft";
            reject.textContent = "拒绝这条关系";
            reject.addEventListener("click", async () => {
                await readJson(
                    await fetch("/api/knowledge-graph/edges/" + encodeURIComponent(edge.id) + "/reject", {
                        method: "POST",
                    })
                );
                if (centerId) await showNode(centerId);
            });
            block.appendChild(reject);
            edgesEl.appendChild(block);
        });
    }

    async function showNode(nodeId) {
        centerId = nodeId;
        const include = proposedEl.checked ? "true" : "false";
        const detail = await readJson(
            await fetch("/api/knowledge-graph/nodes/" + encodeURIComponent(nodeId))
        );
        const edges = await readJson(
            await fetch(
                "/api/knowledge-graph/nodes/" +
                    encodeURIComponent(nodeId) +
                    "/neighbors?include_proposed=" +
                    include
            )
        );
        drawGraph(detail, edges);
        renderEdges(edges);
    }

    async function loadCandidates() {
        const rows = await readJson(
            await fetch("/api/knowledge-graph/candidates?status=open")
        );
        candidatesEl.replaceChildren();
        if (!rows.length) {
            candidatesEl.textContent = "没有待处理候选";
            return;
        }
        rows.forEach((row) => {
            const item = document.createElement("div");
            item.className = "kg-candidate kg-item";
            const label = document.createElement("span");
            label.textContent =
                (row.proposed_name || row.left_node_id || "候选") + " · " + (row.reason || "");
            item.appendChild(label);
            if (row.right_node_id && row.left_node_id) {
                const merge = document.createElement("button");
                merge.type = "button";
                merge.className = "btn btn-soft";
                merge.textContent = "合并";
                merge.addEventListener("click", async () => {
                    await readJson(
                        await fetch(
                            "/api/knowledge-graph/nodes/" + encodeURIComponent(row.right_node_id) + "/merge",
                            {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ into_id: row.left_node_id }),
                            }
                        )
                    );
                    await loadCandidates();
                    if (centerId) await showNode(centerId);
                });
                item.appendChild(merge);
            }
            const dismiss = document.createElement("button");
            dismiss.type = "button";
            dismiss.className = "btn btn-soft";
            dismiss.textContent = "忽略";
            dismiss.addEventListener("click", async () => {
                await readJson(
                    await fetch(
                        "/api/knowledge-graph/candidates/" + encodeURIComponent(row.id) + "/dismiss",
                        { method: "POST" }
                    )
                );
                await loadCandidates();
            });
            item.appendChild(dismiss);
            candidatesEl.appendChild(item);
        });
    }

    document.getElementById("kg-enable").addEventListener("click", async () => {
        await readJson(
            await fetch("/api/knowledge-graph/settings", {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ enabled: true }),
            })
        );
        await refreshStatus();
    });

    document.getElementById("kg-backfill").addEventListener("click", async () => {
        if (!enabled) return;
        await readJson(await fetch("/api/knowledge-graph/backfill", { method: "POST" }));
        await refreshStatus();
    });

    searchEl.addEventListener("input", () => {
        window.clearTimeout(searchTimer);
        searchTimer = window.setTimeout(() => {
            runSearch().catch((error) => {
                statusEl.textContent = error.message;
            });
        }, 200);
    });

    proposedEl.addEventListener("change", () => {
        if (centerId) {
            showNode(centerId).catch((error) => {
                statusEl.textContent = error.message;
            });
        }
    });

    refreshStatus().catch((error) => {
        statusEl.textContent = error.message;
    });
})();
