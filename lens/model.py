"""Snapshot model helpers, constructors, IO, and merging."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "0.1"

LAYER_OF_SOURCE: dict[str, str] = {
    "aws": "infra",
    "k8s": "workload",
    "dynatrace": "runtime",
    "gitlab": "delivery",
}
SOURCE_OF_LAYER: dict[str, str] = {layer: src for src, layer in LAYER_OF_SOURCE.items()}
VALID_LAYERS: tuple[str, ...] = ("infra", "workload", "runtime", "delivery")
VALID_EDGE_TYPES: tuple[str, ...] = (
    "CONTAINS",
    "OWNS",
    "SELECTS",
    "RUNS_ON",
    "CALLS",
    "IS",
    "EXPOSED_BY",
    "BUILT_FROM",
)


def utc_now() -> str:
    """Return current UTC timestamp in RFC 3339 format ending in 'Z'."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_node(
    id: str,
    kind: str,
    source: str,
    attrs: dict[str, Any] | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Construct a node dict with layer derived from source."""
    if source not in LAYER_OF_SOURCE:
        raise ValueError(f"Unknown collector source: {source!r}")
    return {
        "id": id,
        "kind": kind,
        "layer": LAYER_OF_SOURCE[source],
        "source": source,
        "attrs": dict(attrs or {}),
        "observed_at": observed_at or utc_now(),
    }


def make_edge(
    from_id: str,
    to_id: str,
    edge_type: str,
    source: str,
    confidence: str = "exact",
    attrs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct an edge dict."""
    edge: dict[str, Any] = {
        "from": from_id,
        "to": to_id,
        "type": edge_type,
        "source": source,
        "confidence": confidence,
    }
    if attrs:
        edge["attrs"] = dict(attrs)
    return edge


def make_gap(node_id: str, missing_layer: str, reason: str) -> dict[str, Any]:
    """Construct a gap marker dict."""
    return {
        "node": node_id,
        "missing_layer": missing_layer,
        "reason": reason,
    }


def make_snapshot(
    sources: list[dict[str, Any]],
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    gaps: list[dict[str, Any]] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Construct a complete snapshot dict."""
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at or utc_now(),
        "sources": list(sources),
        "nodes": list(nodes),
        "edges": list(edges),
        "gaps": list(gaps or []),
    }


def load_snapshot(path: str | Path) -> dict[str, Any]:
    """Read a JSON snapshot from disk."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save_snapshot(snapshot: dict[str, Any], path: str | Path, validate: bool = True) -> Path:
    """Write a JSON snapshot to disk (validating first by default)."""
    if validate:
        from .validate import assert_valid_snapshot

        assert_valid_snapshot(snapshot)
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    return dest


def _merge_attrs(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(existing)
    for key, value in incoming.items():
        if value is not None and value != "" and value != [] and value != {}:
            merged[key] = copy.deepcopy(value)
        elif key not in merged:
            merged[key] = copy.deepcopy(value)
    return merged


def merge_snapshots(
    snapshots: list[dict[str, Any]],
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Merge multiple snapshots deterministically.

    - sources: deduplicated by (source, scope), keeping latest collected_at
    - nodes: deduplicated by id, keeping latest observed_at and merging non-empty attrs
    - edges: deduplicated by (from, type, to), preferring confidence='exact'
    - gaps: deduplicated by (node, missing_layer)
    """
    sources_by_key: dict[tuple[str, str | None], dict[str, Any]] = {}
    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    gaps_by_key: dict[tuple[str, str], dict[str, Any]] = {}

    for snap in snapshots:
        for run in snap.get("sources", []):
            key = (run["source"], run.get("scope"))
            prev = sources_by_key.get(key)
            if prev is None or run["collected_at"] >= prev["collected_at"]:
                sources_by_key[key] = copy.deepcopy(run)

        for node in snap.get("nodes", []):
            nid = node["id"]
            prev = nodes_by_id.get(nid)
            if prev is None:
                nodes_by_id[nid] = copy.deepcopy(node)
            else:
                if node["observed_at"] >= prev["observed_at"]:
                    merged_attrs = _merge_attrs(prev.get("attrs", {}), node.get("attrs", {}))
                    updated = copy.deepcopy(node)
                    updated["attrs"] = merged_attrs
                    nodes_by_id[nid] = updated
                else:
                    prev["attrs"] = _merge_attrs(node.get("attrs", {}), prev.get("attrs", {}))

        for edge in snap.get("edges", []):
            key = (edge["from"], edge["type"], edge["to"])
            prev = edges_by_key.get(key)
            if prev is None:
                edges_by_key[key] = copy.deepcopy(edge)
            elif prev["confidence"] != "exact" and edge["confidence"] == "exact":
                edges_by_key[key] = copy.deepcopy(edge)
            elif edge.get("attrs") and not prev.get("attrs"):
                prev["attrs"] = copy.deepcopy(edge["attrs"])

        for gap in snap.get("gaps", []):
            key = (gap["node"], gap["missing_layer"])
            if key not in gaps_by_key:
                gaps_by_key[key] = copy.deepcopy(gap)

    return make_snapshot(
        sources=sorted(sources_by_key.values(), key=lambda r: (r["source"], r.get("scope") or "")),
        nodes=sorted(nodes_by_id.values(), key=lambda n: n["id"]),
        edges=sorted(edges_by_key.values(), key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=sorted(gaps_by_key.values(), key=lambda g: (g["node"], g["missing_layer"])),
        generated_at=generated_at or utc_now(),
    )
