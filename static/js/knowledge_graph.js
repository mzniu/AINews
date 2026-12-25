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

    const TYPE_COLOR = {
        person: "#68bdf6",
        organization: "#f16667",
        product: "#d9c8ae",
        model: "#a4dd00",
        paper: "#8dcc93",
        dataset: "#c990c0",
        benchmark: "#f79767",
        project: "#57c7e3",
        framework: "#ffc454",
        chip: "#da7194",
        compute: "#569480",
        method: "#4c8eda",
        capability: "#a5abb6",
        scene: "#9b7dd4",
        policy: "#ff756e",
        event: "#f2b701",
    };
    const TYPE_LABEL = {
        person: "人物",
        organization: "机构",
        product: "产品",
        model: "模型",
        paper: "论文",
        dataset: "数据集",
        benchmark: "评测",
        project: "项目",
        framework: "框架",
        chip: "芯片",
        compute: "算力",
        method: "方法",
        capability: "能力",
        scene: "场景",
        policy: "政策",
        event: "事件",
    };
    const modalEl = document.getElementById("kg-modal");
    const modalCountEl = document.getElementById("kg-modal-count");
    const modalCanvasEl = document.getElementById("kg-modal-canvas");
    const legendEl = document.getElementById("kg-legend");
    let graphState = null;

    function closeGraphModal() {
        modalEl.hidden = true;
    }

    async function loadFullGraph(includeProposed) {
        const flag = includeProposed ? "true" : "false";
        const direct = await fetch("/api/knowledge-graph/graph?include_proposed=" + flag);
        if (direct.ok) return direct.json();
        const nodes = await readJson(await fetch("/api/knowledge-graph/nodes?q=&limit=20"));
        const edgeMap = new Map();
        for (const node of nodes) {
            const edges = await readJson(
                await fetch(
                    "/api/knowledge-graph/nodes/" +
                        encodeURIComponent(node.id) +
                        "/neighbors?include_proposed=" +
                        flag
                )
            );
            edges.forEach((edge) => edgeMap.set(edge.id, edge));
        }
        return { nodes: nodes, edges: Array.from(edgeMap.values()), truncated: nodes.length >= 20 };
    }

    function layoutGraph(nodes, edges) {
        const width = 1000;
        const height = 680;
        nodes.forEach((node, index) => {
            const angle = (Math.PI * 2 * index) / Math.max(nodes.length, 1);
            const ring = 180 + (index % 5) * 28;
            node.x = width / 2 + Math.cos(angle) * ring;
            node.y = height / 2 + Math.sin(angle) * ring * 0.72;
            node.vx = 0;
            node.vy = 0;
        });
        const byId = new Map(nodes.map((node) => [node.id, node]));
        for (let step = 0; step < 160; step += 1) {
            for (let i = 0; i < nodes.length; i += 1) {
                for (let j = i + 1; j < nodes.length; j += 1) {
                    const left = nodes[i];
                    const right = nodes[j];
                    let dx = right.x - left.x;
                    let dy = right.y - left.y;
                    let dist = Math.hypot(dx, dy) || 0.1;
                    const force = 4200 / (dist * dist);
                    dx = (dx / dist) * force;
                    dy = (dy / dist) * force;
                    left.vx -= dx;
                    left.vy -= dy;
                    right.vx += dx;
                    right.vy += dy;
                }
            }
            edges.forEach((edge) => {
                const src = byId.get(edge.src_id);
                const dst = byId.get(edge.dst_id);
                if (!src || !dst) return;
                let dx = dst.x - src.x;
                let dy = dst.y - src.y;
                const dist = Math.hypot(dx, dy) || 0.1;
                const force = (dist - 150) * 0.015;
                dx = (dx / dist) * force;
                dy = (dy / dist) * force;
                src.vx += dx;
                src.vy += dy;
                dst.vx -= dx;
                dst.vy -= dy;
            });
            nodes.forEach((node) => {
                node.vx += (width / 2 - node.x) * 0.008;
                node.vy += (height / 2 - node.y) * 0.008;
                node.vx *= 0.82;
                node.vy *= 0.82;
                node.x = Math.min(width - 40, Math.max(40, node.x + node.vx));
                node.y = Math.min(height - 40, Math.max(40, node.y + node.vy));
            });
        }
    }

    function edgeEnds(src, dst) {
        const dx = dst.x - src.x;
        const dy = dst.y - src.y;
        const dist = Math.hypot(dx, dy) || 1;
        return {
            x1: src.x + (dx / dist) * 24,
            y1: src.y + (dy / dist) * 24,
            x2: dst.x - (dx / dist) * 30,
            y2: dst.y - (dy / dist) * 30,
        };
    }

    function updateGraphPositions() {
        const state = graphState;
        if (!state || !state.world) return;
        state.world.setAttribute(
            "transform",
            "translate(" + state.panX + " " + state.panY + ") scale(" + state.zoom + ")"
        );
        const byId = new Map(state.nodes.map((node) => [node.id, node]));
        state.edges.forEach((edge) => {
            const src = byId.get(edge.src_id);
            const dst = byId.get(edge.dst_id);
            if (!src || !dst || !edge.line) return;
            const ends = edgeEnds(src, dst);
            const related = !state.selectedId || state.selectedId === src.id || state.selectedId === dst.id;
            edge.line.setAttribute("x1", String(ends.x1));
            edge.line.setAttribute("y1", String(ends.y1));
            edge.line.setAttribute("x2", String(ends.x2));
            edge.line.setAttribute("y2", String(ends.y2));
            edge.line.setAttribute("stroke", related ? "#8ea0bb" : "#314158");
            edge.label.setAttribute("x", String((ends.x1 + ends.x2) / 2));
            edge.label.setAttribute("y", String((ends.y1 + ends.y2) / 2 - 6));
            edge.label.setAttribute("fill", related ? "#d5e2f2" : "#61748d");
        });
        state.nodes.forEach((node) => {
            node.group.setAttribute("transform", "translate(" + node.x + " " + node.y + ")");
            node.circle.setAttribute("r", state.selectedId === node.id ? "26" : "22");
            node.circle.setAttribute("stroke", state.selectedId === node.id ? "#ffffff" : "transparent");
        });
    }

    function paintGraph() {
        const state = graphState;
        if (!state) return;
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 1000 680");
        const defs = document.createElementNS(svg.namespaceURI, "defs");
        const marker = document.createElementNS(svg.namespaceURI, "marker");
        marker.setAttribute("id", "kg-arrow");
        marker.setAttribute("viewBox", "0 0 10 10");
        marker.setAttribute("refX", "8");
        marker.setAttribute("refY", "5");
        marker.setAttribute("markerWidth", "7");
        marker.setAttribute("markerHeight", "7");
        marker.setAttribute("orient", "auto-start-reverse");
        const head = document.createElementNS(svg.namespaceURI, "path");
        head.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
        head.setAttribute("fill", "#8ea0bb");
        marker.appendChild(head);
        defs.appendChild(marker);
        svg.appendChild(defs);
        const world = document.createElementNS(svg.namespaceURI, "g");
        state.world = world;
        const byId = new Map(state.nodes.map((node) => [node.id, node]));
        state.edges.forEach((edge) => {
            const src = byId.get(edge.src_id);
            const dst = byId.get(edge.dst_id);
            if (!src || !dst) return;
            const line = document.createElementNS(svg.namespaceURI, "line");
            line.setAttribute("stroke-width", "1.4");
            line.setAttribute("marker-end", "url(#kg-arrow)");
            const label = document.createElementNS(svg.namespaceURI, "text");
            label.setAttribute("text-anchor", "middle");
            label.setAttribute("font-size", "12");
            label.textContent = edge.relation_label || edge.relation;
            edge.line = line;
            edge.label = label;
            world.append(line, label);
        });
        state.nodes.forEach((node) => {
            const group = document.createElementNS(svg.namespaceURI, "g");
            group.style.cursor = "grab";
            const circle = document.createElementNS(svg.namespaceURI, "circle");
            circle.setAttribute("fill", TYPE_COLOR[node.node_type] || "#8aa0bd");
            circle.setAttribute("stroke-width", "2");
            const label = document.createElementNS(svg.namespaceURI, "text");
            label.setAttribute("y", "38");
            label.setAttribute("text-anchor", "middle");
            label.setAttribute("fill", "#f4f7fb");
            label.setAttribute("font-size", "13");
            label.textContent = node.canonical_name || node.id;
            group.append(circle, label);
            node.group = group;
            node.circle = circle;
            group.addEventListener("pointerdown", (event) => {
                state.drag = { id: node.id, x: event.clientX, y: event.clientY, nx: node.x, ny: node.y };
                group.setPointerCapture(event.pointerId);
                event.stopPropagation();
            });
            group.addEventListener("pointermove", (event) => {
                if (!state.drag || state.drag.id !== node.id) return;
                const rect = svg.getBoundingClientRect();
                const scale = 1000 / rect.width;
                node.x = state.drag.nx + ((event.clientX - state.drag.x) * scale) / state.zoom;
                node.y = state.drag.ny + ((event.clientY - state.drag.y) * (680 / rect.height)) / state.zoom;
                updateGraphPositions();
            });
            group.addEventListener("pointerup", () => {
                if (!state.drag || state.drag.id !== node.id) return;
                const moved = Math.hypot(node.x - state.drag.nx, node.y - state.drag.ny);
                state.drag = null;
                if (moved < 4) {
                    state.selectedId = state.selectedId === node.id ? "" : node.id;
                    updateGraphPositions();
                }
            });
            world.appendChild(group);
        });
        svg.appendChild(world);
        svg.addEventListener("pointerdown", (event) => {
            if (event.target !== svg) return;
            state.pan = { x: event.clientX, y: event.clientY, panX: state.panX, panY: state.panY };
            state.selectedId = "";
            updateGraphPositions();
        });
        svg.addEventListener("pointermove", (event) => {
            if (!state.pan) return;
            state.panX = state.pan.panX + (event.clientX - state.pan.x);
            state.panY = state.pan.panY + (event.clientY - state.pan.y);
            updateGraphPositions();
        });
        svg.addEventListener("pointerup", () => {
            state.pan = null;
        });
        svg.addEventListener(
            "wheel",
            (event) => {
                event.preventDefault();
                const next = state.zoom * (event.deltaY < 0 ? 1.08 : 0.92);
                state.zoom = Math.min(2.4, Math.max(0.45, next));
                updateGraphPositions();
            },
            { passive: false }
        );
        updateGraphPositions();
        modalCanvasEl.replaceChildren(svg);
    }

    function showFullGraph(graph) {
        const nodes = graph.nodes || [];
        const edges = graph.edges || [];
        const types = Array.from(new Set(nodes.map((node) => node.node_type)));
        legendEl.replaceChildren();
        types.forEach((type) => {
            const item = document.createElement("span");
            item.className = "kg-legend-item";
            const swatch = document.createElement("span");
            swatch.className = "kg-legend-swatch";
            swatch.style.background = TYPE_COLOR[type] || "#8aa0bd";
            item.append(swatch, document.createTextNode(TYPE_LABEL[type] || type));
            legendEl.appendChild(item);
        });
        modalCountEl.textContent =
            nodes.length +
            " 个节点 · " +
            edges.length +
            " 条关系" +
            (graph.truncated ? " · 只显示一部分" : "");
        if (!nodes.length) {
            graphState = null;
            modalCanvasEl.textContent = "";
            const empty = document.createElement("p");
            empty.className = "kg-modal-empty";
            empty.textContent = "还没有可显示的节点。抽完的文章会出现在这里。";
            modalCanvasEl.appendChild(empty);
            return;
        }
        layoutGraph(nodes, edges);
        graphState = { nodes: nodes, edges: edges, zoom: 1, panX: 0, panY: 0, selectedId: "", drag: null, pan: null };
        paintGraph();
    }

    async function openGraphModal() {
        modalEl.hidden = false;
        modalCountEl.textContent = "正在整理全图…";
        legendEl.replaceChildren();
        modalCanvasEl.replaceChildren();
        try {
            showFullGraph(await loadFullGraph(true));
        } catch (error) {
            modalCountEl.textContent = error.message;
        }
    }

    document.getElementById("kg-open-graph").addEventListener("click", () => {
        openGraphModal();
    });
    document.getElementById("kg-modal-close").addEventListener("click", closeGraphModal);
    modalEl.querySelector("[data-close]").addEventListener("click", closeGraphModal);
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !modalEl.hidden) closeGraphModal();
    });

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
        if (!modalEl.hidden) openGraphModal();
    });

    refreshStatus().catch((error) => {
        statusEl.textContent = error.message;
    });
})();
