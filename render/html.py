"""Render an Ecosystem Lens snapshot as one self-contained, offline HTML file."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from lens.views import filter_snapshot

_CYTOSCAPE_JS_PATH = Path(__file__).resolve().parent / "vendor" / "cytoscape.min.js"


def _safe_json_for_script(data: Any) -> str:
    """Serialize JSON safe to embed inside an HTML <script> tag."""
    raw = json.dumps(data, separators=(",", ":"))
    return (
        raw.replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _load_cytoscape_js() -> str:
    if not _CYTOSCAPE_JS_PATH.is_file():
        raise FileNotFoundError(f"Vendored Cytoscape.js bundle missing at {_CYTOSCAPE_JS_PATH}")
    return _CYTOSCAPE_JS_PATH.read_text(encoding="utf-8")


_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root {
    --bg: #f8fafc;
    --surface: #ffffff;
    --surface-muted: #f1f5f9;
    --border: #cbd5e1;
    --text: #0f172a;
    --muted: #475569;
    --accent: #1d4ed8;
    --infra-bg: #fef3c7;
    --infra-fg: #92400e;
    --infra-bd: #d97706;
    --workload-bg: #dbeafe;
    --workload-fg: #1e40af;
    --workload-bd: #2563eb;
    --runtime-bg: #d1fae5;
    --runtime-fg: #065f46;
    --runtime-bd: #059669;
    --delivery-bg: #ede9fe;
    --delivery-fg: #5b21b6;
    --delivery-bd: #7c3aed;
    --gap-bd: #dc2626;
    --gap-bg: #fee2e2;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    height: 100%;
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
  }
  .app {
    display: grid;
    grid-template-rows: auto 1fr;
    height: 100vh;
  }
  .toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    padding: 10px 14px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    z-index: 10;
  }
  .brand {
    font-weight: 700;
    font-size: 14px;
    letter-spacing: -0.01em;
    margin-right: 6px;
    color: var(--text);
  }
  .group {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }
  .sep {
    width: 1px;
    height: 22px;
    background: var(--border);
    margin: 0 2px;
  }
  button, select, input[type="search"] {
    font: inherit;
    font-size: 12px;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text);
    border-radius: 6px;
    padding: 5px 9px;
    cursor: pointer;
  }
  input[type="search"] {
    cursor: text;
    width: 185px;
    padding: 5px 9px;
  }
  button:hover, select:hover { background: var(--surface-muted); }
  button.active {
    background: var(--accent);
    color: #ffffff;
    border-color: var(--accent);
  }
  button.gap-btn {
    border-color: #fca5a5;
    background: var(--gap-bg);
    color: #991b1b;
    font-weight: 600;
  }
  .main {
    display: grid;
    grid-template-columns: 1fr 330px;
    min-height: 0;
    position: relative;
  }
  .canvas-wrap {
    position: relative;
    min-width: 0;
    min-height: 0;
    background:
      radial-gradient(#e2e8f0 1px, transparent 1px) 0 0 / 20px 20px,
      var(--bg);
  }
  #cy {
    width: 100%;
    height: 100%;
    display: block;
  }
  .legend {
    position: absolute;
    left: 12px;
    bottom: 12px;
    background: rgba(255, 255, 255, 0.94);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 11px;
    color: var(--muted);
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    max-width: calc(100% - 24px);
    box-shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
  }
  .legend-item {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    white-space: nowrap;
  }
  .swatch {
    width: 11px;
    height: 11px;
    border-radius: 3px;
    border: 1.5px solid transparent;
    display: inline-block;
  }
  .line-solid, .line-dashed {
    width: 18px;
    height: 0;
    display: inline-block;
    border-top: 2px solid #475569;
  }
  .line-dashed { border-top-style: dashed; }
  .inspector {
    background: var(--surface);
    border-left: 1px solid var(--border);
    overflow-y: auto;
    padding: 14px;
    font-size: 13px;
  }
  .inspector h2 {
    margin: 0 0 8px 0;
    font-size: 14px;
  }
  .inspector h3 {
    margin: 14px 0 6px 0;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
  }
  .kv {
    display: grid;
    grid-template-columns: 96px 1fr;
    gap: 4px 8px;
    font-size: 12px;
    margin-bottom: 4px;
  }
  .kv .k { color: var(--muted); }
  .kv .v { word-break: break-word; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }
  .badge {
    display: inline-block;
    padding: 2px 7px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    margin-right: 4px;
  }
  .badge-infra { background: var(--infra-bg); color: var(--infra-fg); }
  .badge-workload { background: var(--workload-bg); color: var(--workload-fg); }
  .badge-runtime { background: var(--runtime-bg); color: var(--runtime-fg); }
  .badge-delivery { background: var(--delivery-bg); color: var(--delivery-fg); }
  .badge-gap { background: var(--gap-bg); color: #991b1b; }
  .list-item {
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 6px 8px;
    margin-bottom: 6px;
    font-size: 11px;
    cursor: pointer;
    background: var(--bg);
    word-break: break-word;
  }
  .list-item:hover { background: var(--surface-muted); }
  .list-item.gap {
    border-color: #fca5a5;
    background: #fef2f2;
  }
  .muted { color: var(--muted); font-size: 12px; }
  .empty-state {
    position: absolute;
    inset: 0;
    display: none;
    align-items: center;
    justify-content: center;
    color: var(--muted);
    font-size: 14px;
    pointer-events: none;
  }
  @media (max-width: 900px) {
    .main {
      grid-template-columns: 1fr;
      grid-template-rows: 1fr 240px;
    }
    .inspector {
      border-left: 0;
      border-top: 1px solid var(--border);
    }
  }
</style>
</head>
<body>
<div class="app">
  <header class="toolbar">
    <span class="brand">Ecosystem Lens</span>
    <div class="sep"></div>
    <div class="group" id="view-buttons">
      <button data-view="all" class="active">All</button>
      <button data-view="infra">Infra</button>
      <button data-view="workload">Workload</button>
      <button data-view="runtime">Runtime</button>
      <button data-view="delivery">Delivery</button>
    </div>
    <div class="sep"></div>
    <input type="search" id="search-input" placeholder="Search id, kind, or name..." aria-label="Search nodes">
    <select id="layout-select" aria-label="Graph layout">
      <option value="layered" selected>Layered</option>
      <option value="cose">Compound (CoSE)</option>
      <option value="breadthfirst">Hierarchy</option>
    </select>
    <div class="sep"></div>
    <div class="group">
      <button id="focus-1">1-hop</button>
      <button id="focus-2">2-hop</button>
      <button id="focus-reset">Reset</button>
    </div>
    <div class="sep"></div>
    <button id="fit-btn">Fit</button>
    <button id="export-btn">Export PNG</button>
    <button id="gaps-btn" class="gap-btn">Gaps: 0</button>
  </header>
  <div class="main">
    <div class="canvas-wrap">
      <div id="cy"></div>
      <div id="empty-state" class="empty-state">No nodes match the current filter.</div>
      <div class="legend">
        <span class="legend-item"><span class="swatch" style="background:var(--infra-bg);border-color:var(--infra-bd)"></span>infra</span>
        <span class="legend-item"><span class="swatch" style="background:var(--workload-bg);border-color:var(--workload-bd)"></span>workload</span>
        <span class="legend-item"><span class="swatch" style="background:var(--runtime-bg);border-color:var(--runtime-bd)"></span>runtime</span>
        <span class="legend-item"><span class="swatch" style="background:var(--delivery-bg);border-color:var(--delivery-bd)"></span>delivery</span>
        <span class="legend-item"><span class="swatch" style="background:var(--gap-bg);border:1.5px dashed var(--gap-bd)"></span>gap</span>
        <span class="legend-item"><span class="line-solid"></span>exact</span>
        <span class="legend-item"><span class="line-dashed"></span>inferred</span>
      </div>
    </div>
    <aside class="inspector" id="inspector"></aside>
  </div>
</div>

<script id="cytoscape-lib">
__CYTOSCAPE_JS__
</script>
<script id="snapshot-data" type="application/json">__SNAPSHOT_JSON__</script>
<script id="lens-app">
(function () {
  "use strict";

  const snapshot = JSON.parse(document.getElementById("snapshot-data").textContent);
  const LAYER_ORDER = ["delivery", "runtime", "workload", "infra"];
  const LAYER_COLORS = {
    infra:    { bg: "#fef3c7", bd: "#d97706", fg: "#78350f" },
    workload: { bg: "#dbeafe", bd: "#2563eb", fg: "#1e3a8a" },
    runtime:  { bg: "#d1fae5", bd: "#059669", fg: "#064e3b" },
    delivery: { bg: "#ede9fe", bd: "#7c3aed", fg: "#4c1d95" }
  };

  const gapsByNode = new Map();
  for (const gap of snapshot.gaps || []) {
    if (!gapsByNode.has(gap.node)) {
      gapsByNode.set(gap.node, []);
    }
    gapsByNode.get(gap.node).push(gap);
  }

  function shortLabel(node) {
    const attrs = node.attrs || {};
    if (attrs.name) {
      return node.kind + "\n" + attrs.name;
    }
    const key = node.id.split(":").slice(2).join(":");
    const tail = key.includes("/") ? key.split("/").pop() : key;
    const clipped = tail.length > 26 ? tail.slice(0, 23) + "..." : tail;
    return node.kind + "\n" + clipped;
  }

  const elements = [];
  for (const node of snapshot.nodes || []) {
    const hasGap = gapsByNode.has(node.id);
    elements.push({
      group: "nodes",
      data: {
        id: node.id,
        label: shortLabel(node),
        kind: node.kind,
        layer: node.layer,
        source: node.source,
        observed_at: node.observed_at,
        attrs: node.attrs || {},
        hasGap: hasGap ? "yes" : "no",
        gapCount: hasGap ? gapsByNode.get(node.id).length : 0
      }
    });
  }
  for (let i = 0; i < (snapshot.edges || []).length; i++) {
    const edge = snapshot.edges[i];
    elements.push({
      group: "edges",
      data: {
        id: "e" + i,
        source: edge.from,
        target: edge.to,
        type: edge.type,
        edgeSource: edge.source,
        confidence: edge.confidence,
        attrs: edge.attrs || {}
      }
    });
  }

  function computeLayeredPositions(nodesCollection) {
    const positions = {};
    const buckets = new Map();
    for (const layer of LAYER_ORDER) {
      buckets.set(layer, []);
    }
    nodesCollection.forEach((n) => {
      const layer = n.data("layer");
      if (!buckets.has(layer)) {
        buckets.set(layer, []);
      }
      buckets.get(layer).push(n);
    });
    const xGap = 195;
    const yGap = 190;
    let rowIdx = 0;
    for (const [, list] of buckets.entries()) {
      if (list.length === 0) {
        continue;
      }
      list.sort((a, b) => {
        const ka = a.data("kind") + "|" + a.id();
        const kb = b.data("kind") + "|" + b.id();
        return ka.localeCompare(kb);
      });
      const maxPerRow = Math.max(4, Math.min(8, Math.ceil(Math.sqrt(list.length * 2))));
      for (let i = 0; i < list.length; i++) {
        const subRow = Math.floor(i / maxPerRow);
        const col = i % maxPerRow;
        const itemsInSubRow = Math.min(maxPerRow, list.length - subRow * maxPerRow);
        const xOffset = -((itemsInSubRow - 1) * xGap) / 2;
        positions[list[i].id()] = {
          x: xOffset + col * xGap,
          y: (rowIdx + subRow * 0.52) * yGap
        };
      }
      rowIdx += Math.max(1, Math.ceil(list.length / maxPerRow) * 0.65 + 0.55);
    }
    return positions;
  }

  const cy = cytoscape({
    container: document.getElementById("cy"),
    elements: elements,
    minZoom: 0.15,
    maxZoom: 3.0,
    style: [
      {
        selector: "node",
        style: {
          "label": "data(label)",
          "text-wrap": "wrap",
          "text-max-width": 150,
          "font-size": 10,
          "font-family": "ui-sans-serif, system-ui, sans-serif",
          "text-valign": "center",
          "text-halign": "center",
          "shape": "round-rectangle",
          "width": 156,
          "height": 46,
          "padding": 6,
          "border-width": 1.6,
          "color": "#0f172a",
          "background-color": "#e2e8f0",
          "border-color": "#64748b"
        }
      },
      {
        selector: "node[layer = 'infra']",
        style: {
          "background-color": LAYER_COLORS.infra.bg,
          "border-color": LAYER_COLORS.infra.bd,
          "color": LAYER_COLORS.infra.fg
        }
      },
      {
        selector: "node[layer = 'workload']",
        style: {
          "background-color": LAYER_COLORS.workload.bg,
          "border-color": LAYER_COLORS.workload.bd,
          "color": LAYER_COLORS.workload.fg
        }
      },
      {
        selector: "node[layer = 'runtime']",
        style: {
          "background-color": LAYER_COLORS.runtime.bg,
          "border-color": LAYER_COLORS.runtime.bd,
          "color": LAYER_COLORS.runtime.fg
        }
      },
      {
        selector: "node[layer = 'delivery']",
        style: {
          "background-color": LAYER_COLORS.delivery.bg,
          "border-color": LAYER_COLORS.delivery.bd,
          "color": LAYER_COLORS.delivery.fg
        }
      },
      {
        selector: "node[hasGap = 'yes']",
        style: {
          "border-color": "#dc2626",
          "border-style": "dashed",
          "border-width": 2.4
        }
      },
      {
        selector: "node:selected",
        style: {
          "border-color": "#0f172a",
          "border-width": 3,
          "overlay-opacity": 0.08,
          "overlay-color": "#1d4ed8"
        }
      },
      {
        selector: "edge",
        style: {
          "curve-style": "bezier",
          "width": 1.4,
          "line-color": "#94a3b8",
          "target-arrow-color": "#94a3b8",
          "target-arrow-shape": "triangle",
          "arrow-scale": 0.8,
          "label": "data(type)",
          "font-size": 8,
          "color": "#475569",
          "text-background-color": "#f8fafc",
          "text-background-opacity": 0.85,
          "text-background-padding": 2
        }
      },
      {
        selector: "edge[edgeSource = 'join']",
        style: {
          "line-color": "#2563eb",
          "target-arrow-color": "#2563eb",
          "width": 2.0
        }
      },
      {
        selector: "edge[type = 'CALLS']",
        style: {
          "line-color": "#059669",
          "target-arrow-color": "#059669",
          "width": 2.0
        }
      },
      {
        selector: "edge[confidence = 'inferred']",
        style: {
          "line-style": "dashed",
          "line-dash-pattern": [6, 4]
        }
      },
      {
        selector: ".dim",
        style: {
          "opacity": 0.14
        }
      },
      {
        selector: ".hidden-view",
        style: {
          "display": "none"
        }
      }
    ]
  });

  function runLayout(mode) {
    const visible = cy.nodes().not(".hidden-view");
    const emptyEl = document.getElementById("empty-state");
    emptyEl.style.display = visible.length === 0 ? "flex" : "none";
    if (visible.length === 0) {
      return;
    }
    const visibleEles = visible.union(visible.edgesWith(visible));
    if (mode === "cose") {
      visibleEles.layout({ name: "cose", animate: false, padding: 40, nodeRepulsion: 9000 }).run();
    } else if (mode === "breadthfirst") {
      visibleEles.layout({ name: "breadthfirst", directed: true, animate: false, padding: 40, spacingFactor: 1.15 }).run();
    } else {
      const positions = computeLayeredPositions(visible);
      cy.layout({
        name: "preset",
        positions: (n) => positions[n.id()] || { x: 0, y: 0 },
        animate: false,
        fit: true,
        padding: 40
      }).run();
    }
    cy.fit(visibleEles, 36);
  }

  let currentView = "all";
  let focusedNodeId = null;
  let focusedDepth = null;

  function applyVisibility() {
    cy.batch(() => {
      cy.elements().removeClass("hidden-view dim");
      const query = document.getElementById("search-input").value.trim().toLowerCase();
      let allowed = cy.nodes();

      if (focusedNodeId && focusedDepth !== null) {
        const seed = cy.getElementById(focusedNodeId);
        if (seed && seed.length > 0) {
          let frontier = seed;
          let reach = seed;
          for (let i = 0; i < focusedDepth; i++) {
            const next = frontier.closedNeighborhood("node");
            reach = reach.union(next);
            frontier = next;
          }
          allowed = reach;
        }
      }

      if (currentView !== "all") {
        allowed = allowed.filter((n) => n.data("layer") === currentView);
      }

      cy.nodes().not(allowed).addClass("hidden-view");
      cy.edges().forEach((e) => {
        if (e.source().hasClass("hidden-view") || e.target().hasClass("hidden-view")) {
          e.addClass("hidden-view");
        }
      });

      if (query) {
        const matches = allowed.filter((n) => {
          const hay = (n.id() + " " + n.data("kind") + " " + JSON.stringify(n.data("attrs") || {})).toLowerCase();
          return hay.includes(query);
        });
        allowed.not(matches).addClass("dim");
        cy.edges().not(".hidden-view").forEach((e) => {
          if (!matches.contains(e.source()) && !matches.contains(e.target())) {
            e.addClass("dim");
          }
        });
      }
    });
    runLayout(document.getElementById("layout-select").value);
  }

  const inspector = document.getElementById("inspector");

  function clearEl(el) {
    while (el.firstChild) {
      el.removeChild(el.firstChild);
    }
  }

  function addEl(parent, tag, text, cls) {
    const el = document.createElement(tag);
    if (cls) {
      el.className = cls;
    }
    if (text !== undefined && text !== null) {
      el.textContent = String(text);
    }
    parent.appendChild(el);
    return el;
  }

  function addKv(parent, key, value) {
    const row = addEl(parent, "div", null, "kv");
    addEl(row, "div", key, "k");
    addEl(row, "div", typeof value === "object" ? JSON.stringify(value) : value, "v");
  }

  function focusAndSelect(nodeId) {
    const node = cy.getElementById(nodeId);
    if (!node || node.length === 0) {
      return;
    }
    if (node.hasClass("hidden-view")) {
      currentView = "all";
      focusedNodeId = null;
      focusedDepth = null;
      document.querySelectorAll("#view-buttons button").forEach((b) => {
        b.classList.toggle("active", b.dataset.view === "all");
      });
      applyVisibility();
    }
    cy.elements().unselect();
    node.select();
    cy.animate({ center: { eles: node } }, { duration: 180 });
    renderNodeInspector(node);
  }

  function renderSummary() {
    clearEl(inspector);
    addEl(inspector, "h2", "Snapshot summary");
    addKv(inspector, "generated", snapshot.generated_at || "n/a");
    addKv(inspector, "nodes", (snapshot.nodes || []).length);
    addKv(inspector, "edges", (snapshot.edges || []).length);
    addKv(inspector, "gaps", (snapshot.gaps || []).length);

    addEl(inspector, "h3", "Sources");
    for (const run of snapshot.sources || []) {
      const box = addEl(inspector, "div", null, "list-item");
      addEl(box, "div", run.source + (run.scope ? " (" + run.scope + ")" : ""));
      addEl(box, "div", run.collected_at || "", "muted");
    }
    if (!snapshot.sources || snapshot.sources.length === 0) {
      addEl(inspector, "p", "No sources recorded.", "muted");
    }

    addEl(inspector, "h3", "Gaps");
    if ((snapshot.gaps || []).length === 0) {
      addEl(inspector, "p", "No gaps detected for collected layers.", "muted");
    } else {
      for (const gap of snapshot.gaps) {
        const item = addEl(inspector, "div", null, "list-item gap");
        addEl(item, "div", gap.node);
        addEl(item, "div", "missing " + gap.missing_layer + ": " + gap.reason, "muted");
        item.addEventListener("click", () => focusAndSelect(gap.node));
      }
    }
    addEl(inspector, "p", "Click any node or edge to inspect details.", "muted");
  }

  function renderNodeInspector(node) {
    clearEl(inspector);
    const data = node.data();
    const badgeWrap = addEl(inspector, "div");
    addEl(badgeWrap, "span", data.layer, "badge badge-" + data.layer);
    if (data.hasGap === "yes") {
      addEl(badgeWrap, "span", data.gapCount + " gap(s)", "badge badge-gap");
    }
    addEl(inspector, "h2", data.kind);
    addKv(inspector, "id", data.id);
    addKv(inspector, "source", data.source);
    addKv(inspector, "observed", data.observed_at);

    const attrs = data.attrs || {};
    const keys = Object.keys(attrs).sort();
    addEl(inspector, "h3", "Attributes");
    if (keys.length === 0) {
      addEl(inspector, "p", "No attributes.", "muted");
    } else {
      for (const k of keys) {
        addKv(inspector, k, attrs[k]);
      }
    }

    const nodeGaps = gapsByNode.get(data.id) || [];
    if (nodeGaps.length > 0) {
      addEl(inspector, "h3", "Gaps");
      for (const g of nodeGaps) {
        const item = addEl(inspector, "div", "missing " + g.missing_layer + ": " + g.reason, "list-item gap");
        item.style.cursor = "default";
      }
    }

    const edges = node.connectedEdges().not(".hidden-view");
    addEl(inspector, "h3", "Connections (" + edges.length + ")");
    if (edges.length === 0) {
      addEl(inspector, "p", "No visible connections.", "muted");
    } else {
      edges.forEach((e) => {
        const outgoing = e.source().id() === data.id;
        const other = outgoing ? e.target() : e.source();
        const label = outgoing
          ? "-[" + e.data("type") + "]-> " + other.id()
          : "<-[" + e.data("type") + "]- " + other.id();
        const item = addEl(inspector, "div", null, "list-item");
        addEl(item, "div", label);
        addEl(item, "div", e.data("edgeSource") + " · " + e.data("confidence"), "muted");
        item.addEventListener("click", () => focusAndSelect(other.id()));
      });
    }
  }

  function renderEdgeInspector(edge) {
    clearEl(inspector);
    const data = edge.data();
    addEl(inspector, "h2", data.type);
    addKv(inspector, "from", data.source);
    addKv(inspector, "to", data.target);
    addKv(inspector, "source", data.edgeSource);
    addKv(inspector, "confidence", data.confidence);
    const attrs = data.attrs || {};
    const keys = Object.keys(attrs).sort();
    if (keys.length > 0) {
      addEl(inspector, "h3", "Attributes");
      for (const k of keys) {
        addKv(inspector, k, attrs[k]);
      }
    }
  }

  cy.on("tap", "node", (evt) => {
    renderNodeInspector(evt.target);
  });
  cy.on("tap", "edge", (evt) => {
    renderEdgeInspector(evt.target);
  });
  cy.on("tap", (evt) => {
    if (evt.target === cy) {
      renderSummary();
    }
  });

  document.querySelectorAll("#view-buttons button").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentView = btn.dataset.view;
      document.querySelectorAll("#view-buttons button").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      applyVisibility();
    });
  });

  document.getElementById("search-input").addEventListener("input", () => applyVisibility());
  document.getElementById("layout-select").addEventListener("change", (evt) => runLayout(evt.target.value));
  document.getElementById("fit-btn").addEventListener("click", () => {
    const visible = cy.elements().not(".hidden-view");
    if (visible.length > 0) {
      cy.fit(visible, 36);
    }
  });
  document.getElementById("export-btn").addEventListener("click", () => {
    const pngData = cy.png({ full: true, bg: "#f8fafc", scale: 2 });
    const link = document.createElement("a");
    link.href = pngData;
    link.download = "ecosystem-lens.png";
    link.click();
  });

  document.getElementById("focus-1").addEventListener("click", () => {
    const sel = cy.nodes(":selected");
    if (sel.length > 0) {
      focusedNodeId = sel[0].id();
      focusedDepth = 1;
      applyVisibility();
    }
  });
  document.getElementById("focus-2").addEventListener("click", () => {
    const sel = cy.nodes(":selected");
    if (sel.length > 0) {
      focusedNodeId = sel[0].id();
      focusedDepth = 2;
      applyVisibility();
    }
  });
  document.getElementById("focus-reset").addEventListener("click", () => {
    focusedNodeId = null;
    focusedDepth = null;
    document.getElementById("search-input").value = "";
    currentView = "all";
    document.querySelectorAll("#view-buttons button").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === "all");
    });
    applyVisibility();
    renderSummary();
  });

  const gapsBtn = document.getElementById("gaps-btn");
  gapsBtn.textContent = "Gaps: " + (snapshot.gaps || []).length;
  gapsBtn.addEventListener("click", () => renderSummary());

  runLayout("layered");
  renderSummary();
})();
</script>
</body>
</html>
"""


def render_html(
    snapshot: dict[str, Any],
    view: str = "all",
    focus: str | None = None,
    depth: int = 2,
    title: str = "Ecosystem Lens",
) -> str:
    """Return a single self-contained HTML string visualizing the snapshot."""
    filtered = filter_snapshot(snapshot, view=view, focus=focus, depth=depth)
    cy_js = _load_cytoscape_js().replace("</script", "<\\/script")
    snap_json = _safe_json_for_script(filtered)
    safe_title = html.escape(title, quote=True)
    return (
        _HTML_TEMPLATE.replace("__TITLE__", safe_title)
        .replace("__CYTOSCAPE_JS__", cy_js)
        .replace("__SNAPSHOT_JSON__", snap_json)
    )


def write_html(
    snapshot: dict[str, Any],
    out_path: str | Path,
    view: str = "all",
    focus: str | None = None,
    depth: int = 2,
    title: str = "Ecosystem Lens",
) -> Path:
    """Render and write a self-contained HTML visualization file."""
    content = render_html(snapshot, view=view, focus=focus, depth=depth, title=title)
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return dest
