# Ecosystem Lens

One graph of a software ecosystem, joined from four sources and drawn as self-contained HTML views:

| Source | Layer | Question |
|---|---|---|
| AWS | infra | What does it run on? |
| Kubernetes | workload | What is supposed to run, and where? |
| Dynatrace | runtime | What actually talks to what, and how well? |
| GitLab | delivery | Where did it come from? |

Status: **Brick 0 (foundations)**. Nothing collects or renders yet.

- `docs/ARCHITECTURE.md`: pipeline, online and offline modes
- `docs/DATA_MODEL.md`: node, edge and gap shapes, ID scheme, joins
- `schema/graph.schema.json`: the snapshot contract
- `fixtures/tiny.json`: hand-written snapshot used by tests

```bash
uv sync
uv run pytest
```

Read-only access everywhere. Snapshots are sensitive and never committed (`snapshots/` is gitignored).
