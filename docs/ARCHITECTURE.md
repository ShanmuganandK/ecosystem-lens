# Architecture

## Principle: one graph, many views

We don't merge four visualizations. We merge four sources into **one graph**, then draw **views** of it. Each source already draws its own picture; the product is the connections between them.

A view is a filter over the one graph (`infra`, `workload`, `runtime`, `delivery`, or `all`). Adding a source adds nodes, edges and joins. It never requires rebuilding the renderer.

## Pipeline

```
 AWS CLI ─┐
 kubectl ─┤  collectors  ──►  snapshot store  ──►  join  ──►  renderer  ──►  view.html
 dtctl   ─┤  (one per        (JSON files,         (plain      (Cytoscape.js
 GitLab  ─┘   source)         one per run)         code)       inlined)
                                                       │
                                                       └──►  LLM layer (optional, later)
                                                             reads graph JSON only
```

| Stage | Responsibility | Never does |
|---|---|---|
| **Collector** | Calls one source read-only, transforms its output into nodes and edges of one layer, writes a per-source snapshot. | Writes to the source. Reads Secrets, env values or ConfigMap data. Knows about other sources. |
| **Snapshot store** | Plain JSON files that validate against `schema/graph.schema.json`. The seam between collecting and drawing. | Lives in git (`snapshots/` is ignored). |
| **Join** | Deterministic code that adds cross-layer edges (`IS`, `RUNS_ON`, `BUILT_FROM`, `EXPOSED_BY`) and gap markers. Output is another valid snapshot. | Guesses. A name match is marked `inferred`, never `exact`. |
| **Renderer** | Reads a snapshot, applies a view filter and scope, writes one self-contained HTML file. | Makes network calls, at build time or in the browser. |
| **LLM layer** (optional) | Turns a question into scope flags; summarises the graph. | Draws, joins, or reads raw CLI output. Mentions an edge not in the graph. |

### Why the snapshot seam matters

Collectors and the renderer never talk to each other. Everything they share is a file. That one decision gives us:

- **Offline mode for free**: a snapshot is a file you can carry, diff and render with no live access.
- **Testability**: every collector ships a recorded fixture; tests and demos need no live access.
- **Diffs**: stable IDs (see `DATA_MODEL.md`) mean two snapshots can be compared to show what changed.
- **LLM out of the drawing path**: the picture is always produced by deterministic code.

## Modes

| Mode | Command shape (target) | Needs access to |
|---|---|---|
| **Online** | `lens collect --sources k8s,aws` then `lens render` | The live sources, read-only |
| **Offline** | `lens render snapshots/2026-12-19T09-00.json --view all` | Nothing. A snapshot file only |

Online is just "collect, then run offline". There is no separate live-rendering path.

## Sync loop (borrowed from Cartography)

Each collector follows **get → transform → load → cleanup**:

1. **get**: call the source API/CLI.
2. **transform**: map raw objects to nodes and edges with stable IDs.
3. **load**: write them into the snapshot with this run's `observed_at`.
4. **cleanup**: anything from this source not seen in this run is not carried forward.

Because each run writes a fresh snapshot, cleanup is mostly free: stale nodes simply aren't in the new file. Cartography needs update tags because Neo4j is a long-lived store; we will study whether we need an equivalent (Brick 1).

## Layout

```
docs/          ARCHITECTURE.md, DATA_MODEL.md, study notes
docs/adr/      one file per decision
schema/        graph.schema.json (the snapshot contract)
collectors/    one module per source (Brick 2+)
render/        HTML renderer (Brick 2+)
fixtures/      hand-written and recorded snapshots for tests
snapshots/     real snapshots — gitignored, sensitive
tests/         pytest
```

## Guardrails

- **Read-only everywhere**: AWS `ViewOnlyAccess`, Kubernetes `view` ClusterRole, Dynatrace read scopes, GitLab `read_api`.
- **Never collected**: Kubernetes Secrets, environment variable values, ConfigMap data.
- **Snapshots are sensitive**: a full architecture map is also an attacker's map. Never commit them.
- **Fixtures first**: build each layer against fixtures and personal sandboxes; company systems only after a brick works end to end.

## Bricks

| Brick | Adds |
|---|---|
| 0 | Repo, these docs, schema, tiny fixture |
| 1 | Cartography study, ADR-001 (AWS collector) |
| 2 | Kubernetes collector + first self-contained HTML |
| 3 | AWS collector + node↔EC2 join |
| 4 | Dynatrace runtime layer |
| 5 | GitLab delivery layer |
| 6 | Views, focus/depth scoping, snapshot diff |
| 7 | Optional LLM layer |
| 8 | Packaging as a Claude Code skill / MCP server |
