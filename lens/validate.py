"""JSON Schema and graph-wide invariant validation for Ecosystem Lens snapshots."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .model import LAYER_OF_SOURCE

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema" / "graph.schema.json"
_SCHEMA: dict[str, Any] = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def get_schema() -> dict[str, Any]:
    """Return the parsed JSON Schema dict."""
    return _SCHEMA


def schema_errors(snapshot: dict[str, Any]) -> list[str]:
    """Validate snapshot against schema/graph.schema.json (Draft 2020-12)."""
    validator = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())
    return [e.message for e in validator.iter_errors(snapshot)]


def graph_errors(snapshot: dict[str, Any]) -> list[str]:
    """Check graph-wide rules JSON Schema cannot express (docs/DATA_MODEL.md).

    1. Node IDs are unique.
    2. Every edge's `from` and `to` exist.
    3. A node's ID prefix equals its `source`.
    4. Edges between layers have `source: join`; edges within a layer do not.
    5. No duplicate `(from, type, to)`.
    6. Every gap points at an existing node and a layer whose source was collected.
    """
    errors: list[str] = []
    nodes: dict[str, dict[str, Any]] = {}
    for node in snapshot.get("nodes", []):
        nid = node["id"]
        if nid in nodes:
            errors.append(f"duplicate node id {nid}")
        nodes[nid] = node
        if nid.split(":", 1)[0] != node["source"]:
            errors.append(f"id prefix does not match source: {nid}")

    seen: set[tuple[str, str, str]] = set()
    for edge in snapshot.get("edges", []):
        key = (edge["from"], edge["type"], edge["to"])
        if key in seen:
            errors.append(f"duplicate edge {key}")
        seen.add(key)
        missing = [end for end in (edge["from"], edge["to"]) if end not in nodes]
        if missing:
            errors.append(f"edge endpoint not found: {missing}")
            continue
        cross_layer = nodes[edge["from"]]["layer"] != nodes[edge["to"]]["layer"]
        if cross_layer != (edge["source"] == "join"):
            errors.append(f"cross-layer edges must be source=join, others must not: {key}")

    collected_layers = {
        LAYER_OF_SOURCE[run["source"]]
        for run in snapshot.get("sources", [])
        if run.get("source") in LAYER_OF_SOURCE
    }
    for gap in snapshot.get("gaps", []):
        if gap["node"] not in nodes:
            errors.append(f"gap points at unknown node {gap['node']}")
        if gap["missing_layer"] not in collected_layers:
            errors.append(f"gap for a layer that was not collected: {gap['missing_layer']}")
    return errors


def validate_snapshot(snapshot: dict[str, Any]) -> list[str]:
    """Return combined schema and graph-wide errors (empty list means valid)."""
    errs = schema_errors(snapshot)
    if errs:
        return errs
    return graph_errors(snapshot)


def assert_valid_snapshot(snapshot: dict[str, Any]) -> None:
    """Raise ValueError listing all validation errors if snapshot is invalid."""
    errs = validate_snapshot(snapshot)
    if errs:
        joined = "\n  - ".join(errs)
        raise ValueError(f"Invalid snapshot ({len(errs)} error(s)):\n  - {joined}")
