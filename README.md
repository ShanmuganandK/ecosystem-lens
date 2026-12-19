# Ecosystem Lens

One graph of a software ecosystem, joined from four sources and drawn as self-contained HTML views:

| Source | CLI | Layer | Question |
|---|---|---|---|
| AWS | `aws` | infra | What does it run on? |
| Kubernetes | `kubectl` | workload | What is supposed to run, and where? |
| Dynatrace | `dtctl` | runtime | What actually talks to what, and how well? |
| GitLab | `glab` | delivery | Where did it come from? |

Status: **Brick 1 + full offline-testable skeleton complete**. All four read-only CLI collectors (`get → transform`), deterministic cross-layer join engine, gap detection, view/focus filtering, snapshot diffing, self-contained Cytoscape.js HTML renderer, and `lens` CLI are built and verified against recorded raw CLI fixtures. Live collection is ready to run wherever the four CLIs are authenticated.

## Quick start (offline — no CLIs or accounts needed)

```bash
uv sync
uv run pytest -v

# Collect from recorded raw-CLI fixtures, validate, render self-contained HTML
uv run lens collect --from-dir fixtures/raw --out /tmp/demo.json
uv run lens validate /tmp/demo.json
uv run lens render /tmp/demo.json --view all --out /tmp/demo.html
```

Open `/tmp/demo.html` in any browser — Cytoscape.js is inlined, with zero network calls.

## Live usage (on a machine with read-only CLIs)

```bash
uv run lens doctor
uv run lens collect --sources aws,k8s,dynatrace,gitlab \
  --aws-region us-east-1 \
  --k8s-context my-cluster \
  --out snapshots/latest.json
uv run lens render snapshots/latest.json --view all --out view.html
uv run lens diff snapshots/prev.json snapshots/latest.json
```

Useful renderer flags: `--view infra,workload` (or `all`), `--focus checkout`, `--depth 2`.

## Docs & layout

- `docs/ARCHITECTURE.md`: pipeline, online and offline modes, guardrails
- `docs/DATA_MODEL.md`: node, edge and gap shapes, ID scheme, joins
- `docs/CARTOGRAPHY_STUDY.md`: Brick 1 Cartography sync loop & ID reconciliation
- `docs/adr/ADR-001-aws-collector.md`: AWS CLI collector decision
- `docs/adr/ADR-002-k8s-cluster-prefixed-ids.md`: cluster-prefixed K8s IDs (approved)
- `schema/graph.schema.json`: the snapshot contract (Draft 2020-12)
- `lens/`: core model, validator, join engine, view filter, diff, and `lens` CLI
- `collectors/`: read-only `aws`, `k8s`, `dynatrace`, and `gitlab` collectors (`get → transform`)
- `render/`: offline Cytoscape.js HTML renderer (`render/vendor/cytoscape.min.js`)
- `fixtures/`: `tiny.json` and `fixtures/raw/*.json` raw CLI payloads

Read-only access everywhere. Snapshots are sensitive and never committed (`snapshots/` is gitignored).
