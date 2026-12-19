"""View filtering and focus/depth scoping over a snapshot."""

from __future__ import annotations

import copy
from collections import deque
from typing import Any

from .model import VALID_LAYERS, make_snapshot


def parse_view(view: str) -> set[str]:
    """Parse view flag ('all' or comma-separated layers) into a set of layers."""
    cleaned = view.strip().lower()
    if not cleaned or cleaned == "all":
        return set(VALID_LAYERS)
    selected = {item.strip() for item in cleaned.split(",") if item.strip()}
    unknown = sorted(selected - set(VALID_LAYERS))
    if unknown:
        raise ValueError(f"Unknown view layer(s): {', '.join(unknown)}. Valid: all, {', '.join(VALID_LAYERS)}")
    return selected


def filter_snapshot(
    snapshot: dict[str, Any],
    view: str = "all",
    focus: str | None = None,
    depth: int = 2,
) -> dict[str, Any]:
    """Return a filtered snapshot respecting layer view and optional focus/depth BFS.

    When `focus` is given, BFS runs on the full graph up to `depth` hops first so
    cross-layer neighbors remain reachable, then `view` filters the resulting nodes.
    """
    if depth < 0:
        raise ValueError(f"depth must be >= 0, got {depth}")

    allowed_layers = parse_view(view)
    all_nodes = {n["id"]: n for n in snapshot.get("nodes", [])}
    all_edges = snapshot.get("edges", [])

    if focus:
        query = focus.strip().lower()
        if focus in all_nodes:
            seeds = {focus}
        else:
            seeds = {
                nid
                for nid, node in all_nodes.items()
                if query in nid.lower() or query in str(node.get("attrs", {}).get("name", "")).lower()
            }
        adj: dict[str, set[str]] = {nid: set() for nid in all_nodes}
        for edge in all_edges:
            if edge["from"] in adj and edge["to"] in adj:
                adj[edge["from"]].add(edge["to"])
                adj[edge["to"]].add(edge["from"])

        visited: set[str] = set(seeds)
        queue: deque[tuple[str, int]] = deque((nid, 0) for nid in seeds)
        while queue:
            current, dist = queue.popleft()
            if dist >= depth:
                continue
            for nxt in adj.get(current, ()):
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append((nxt, dist + 1))
        kept_ids = {nid for nid in visited if all_nodes[nid]["layer"] in allowed_layers}
    else:
        kept_ids = {nid for nid, node in all_nodes.items() if node["layer"] in allowed_layers}

    kept_nodes = [copy.deepcopy(node) for nid, node in all_nodes.items() if nid in kept_ids]
    kept_edges = [
        copy.deepcopy(edge)
        for edge in all_edges
        if edge["from"] in kept_ids and edge["to"] in kept_ids
    ]
    kept_gaps = [copy.deepcopy(gap) for gap in snapshot.get("gaps", []) if gap["node"] in kept_ids]

    return make_snapshot(
        sources=copy.deepcopy(snapshot.get("sources", [])),
        nodes=sorted(kept_nodes, key=lambda n: n["id"]),
        edges=sorted(kept_edges, key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=sorted(kept_gaps, key=lambda g: (g["node"], g["missing_layer"])),
        generated_at=snapshot.get("generated_at"),
    )
