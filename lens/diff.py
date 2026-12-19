"""Snapshot diffing by stable node IDs, edge tuples, and gaps."""

from __future__ import annotations

from typing import Any


def diff_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare two snapshots and return structured additions, removals, and attr changes."""
    before_nodes = {n["id"]: n for n in before.get("nodes", [])}
    after_nodes = {n["id"]: n for n in after.get("nodes", [])}

    added_nodes = sorted(set(after_nodes) - set(before_nodes))
    removed_nodes = sorted(set(before_nodes) - set(after_nodes))
    changed_nodes: dict[str, dict[str, Any]] = {}
    for nid in sorted(set(before_nodes) & set(after_nodes)):
        b_attrs = before_nodes[nid].get("attrs", {})
        a_attrs = after_nodes[nid].get("attrs", {})
        if b_attrs != a_attrs:
            changed_nodes[nid] = {"before": b_attrs, "after": a_attrs}

    before_edges = {(e["from"], e["type"], e["to"]) for e in before.get("edges", [])}
    after_edges = {(e["from"], e["type"], e["to"]) for e in after.get("edges", [])}
    added_edges = [{"from": f, "type": t, "to": to} for f, t, to in sorted(after_edges - before_edges)]
    removed_edges = [{"from": f, "type": t, "to": to} for f, t, to in sorted(before_edges - after_edges)]

    before_gaps = {(g["node"], g["missing_layer"]): g for g in before.get("gaps", [])}
    after_gaps = {(g["node"], g["missing_layer"]): g for g in after.get("gaps", [])}
    added_gaps = [after_gaps[k] for k in sorted(set(after_gaps) - set(before_gaps))]
    removed_gaps = [before_gaps[k] for k in sorted(set(before_gaps) - set(after_gaps))]

    return {
        "added_nodes": added_nodes,
        "removed_nodes": removed_nodes,
        "changed_nodes": changed_nodes,
        "added_edges": added_edges,
        "removed_edges": removed_edges,
        "added_gaps": added_gaps,
        "removed_gaps": removed_gaps,
    }


def format_diff(diff: dict[str, Any]) -> str:
    """Format a diff dict as concise human-readable text."""
    lines: list[str] = []
    if not any(diff.values()):
        return "No differences."

    if diff["added_nodes"]:
        lines.append(f"+ Nodes ({len(diff['added_nodes'])}):")
        lines.extend(f"  + {nid}" for nid in diff["added_nodes"])
    if diff["removed_nodes"]:
        lines.append(f"- Nodes ({len(diff['removed_nodes'])}):")
        lines.extend(f"  - {nid}" for nid in diff["removed_nodes"])
    if diff["changed_nodes"]:
        lines.append(f"~ Changed nodes ({len(diff['changed_nodes'])}):")
        for nid in diff["changed_nodes"]:
            lines.append(f"  ~ {nid}")
    if diff["added_edges"]:
        lines.append(f"+ Edges ({len(diff['added_edges'])}):")
        lines.extend(f"  + {e['from']} -[{e['type']}]-> {e['to']}" for e in diff["added_edges"])
    if diff["removed_edges"]:
        lines.append(f"- Edges ({len(diff['removed_edges'])}):")
        lines.extend(f"  - {e['from']} -[{e['type']}]-> {e['to']}" for e in diff["removed_edges"])
    if diff["added_gaps"]:
        lines.append(f"+ Gaps ({len(diff['added_gaps'])}):")
        lines.extend(f"  + {g['node']} (missing {g['missing_layer']}: {g['reason']})" for g in diff["added_gaps"])
    if diff["removed_gaps"]:
        lines.append(f"- Gaps ({len(diff['removed_gaps'])}):")
        lines.extend(f"  - {g['node']} (missing {g['missing_layer']}: {g['reason']})" for g in diff["removed_gaps"])
    return "\n".join(lines)
