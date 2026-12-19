"""Dynatrace read-only dtctl collector."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lens.model import make_edge, make_node, make_snapshot, utc_now

from .base import load_raw_json, run_cli


def _build_dql(limit: int = 500) -> str:
    return (
        "fetch dt.entity.service "
        "| fieldsAdd entity.name, serviceType, calls, called_by, runs_on, "
        "k8s.cluster.name, k8s.namespace.name, k8s.workload.name, k8s.workload.uid "
        f"| limit {int(limit)}"
    )


def get(context: str | None = None, timeframe: str = "2h", limit: int = 500) -> dict[str, Any]:
    """Fetch monitored service entities and call relationships via read-only dtctl."""
    cmd = ["dtctl", "query", _build_dql(limit=limit), "-o", "json", "--plain"]
    if context:
        cmd.extend(["--context", context])
    payload = run_cli(cmd)
    if isinstance(payload, list):
        return {"context": context or "dynatrace", "timeframe": timeframe, "records": payload}
    if isinstance(payload, dict):
        result = dict(payload)
        result.setdefault("context", context or "dynatrace")
        result.setdefault("timeframe", timeframe)
        return result
    return {"context": context or "dynatrace", "timeframe": timeframe, "records": []}


def _as_id_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    ids: list[str] = []
    for item in value:
        if isinstance(item, str):
            ids.append(item)
        elif isinstance(item, dict) and item.get("id"):
            ids.append(str(item["id"]))
    return ids


def transform(
    raw: dict[str, Any] | list[dict[str, Any]],
    scope: str | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Transform raw dtctl query JSON into an Ecosystem Lens snapshot."""
    ts = observed_at or utc_now()
    if isinstance(raw, list):
        records = raw
        resolved_scope = scope or "dynatrace"
        timeframe = None
        extra_calls: list[dict[str, Any]] = []
    else:
        records = raw.get("records") or raw.get("services") or []
        resolved_scope = scope or str(raw.get("context") or raw.get("scope") or "dynatrace")
        timeframe = raw.get("timeframe")
        extra_calls = raw.get("calls") or []

    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    pending_calls: list[tuple[str, str, dict[str, Any] | None]] = []

    for rec in records:
        if not isinstance(rec, dict):
            continue
        eid = rec.get("id") or rec.get("entityId")
        if not eid:
            continue
        eid_str = str(eid)
        nid = f"dynatrace:service:{eid_str}"
        attrs: dict[str, Any] = {}
        name = rec.get("entity.name") or rec.get("displayName") or rec.get("name")
        if name:
            attrs["name"] = str(name)
        svc_type = rec.get("serviceType") or rec.get("service_type")
        if svc_type:
            attrs["service_type"] = str(svc_type)
        for raw_key, attr_key in (
            ("k8s.cluster.name", "k8s_cluster"),
            ("k8s_cluster", "k8s_cluster"),
            ("k8s.namespace.name", "k8s_namespace"),
            ("k8s_namespace", "k8s_namespace"),
            ("k8s.workload.name", "k8s_workload"),
            ("k8s_workload", "k8s_workload"),
            ("k8s.workload.uid", "k8s_workload_uid"),
            ("k8s_workload_uid", "k8s_workload_uid"),
        ):
            val = rec.get(raw_key)
            if val:
                attrs[attr_key] = str(val)
        nodes_by_id[nid] = make_node(nid, "Service", "dynatrace", attrs=attrs, observed_at=ts)

        for callee in _as_id_list(rec.get("calls")):
            edge_attrs = {"window": str(timeframe)} if timeframe else None
            pending_calls.append((nid, f"dynatrace:service:{callee}", edge_attrs))
        for caller in _as_id_list(rec.get("called_by")):
            edge_attrs = {"window": str(timeframe)} if timeframe else None
            pending_calls.append((f"dynatrace:service:{caller}", nid, edge_attrs))

    for call in extra_calls:
        if not isinstance(call, dict):
            continue
        src_id = call.get("from")
        dst_id = call.get("to")
        if not src_id or not dst_id:
            continue
        edge_attrs: dict[str, Any] = {}
        for key in ("avg_latency_ms", "error_rate", "window"):
            if call.get(key) is not None:
                edge_attrs[key] = call[key]
        if timeframe and "window" not in edge_attrs:
            edge_attrs["window"] = str(timeframe)
        pending_calls.append(
            (f"dynatrace:service:{src_id}", f"dynatrace:service:{dst_id}", edge_attrs or None)
        )

    for from_id, to_id, edge_attrs in pending_calls:
        if from_id in nodes_by_id and to_id in nodes_by_id:
            key = (from_id, "CALLS", to_id)
            prev = edges_by_key.get(key)
            if prev is None:
                edges_by_key[key] = make_edge(
                    from_id,
                    to_id,
                    "CALLS",
                    source="dynatrace",
                    confidence="exact",
                    attrs=edge_attrs,
                )
            elif edge_attrs:
                merged_attrs = dict(prev.get("attrs") or {})
                merged_attrs.update(edge_attrs)
                prev["attrs"] = merged_attrs

    return make_snapshot(
        sources=[{"source": "dynatrace", "collected_at": ts, "scope": resolved_scope}],
        nodes=sorted(nodes_by_id.values(), key=lambda n: n["id"]),
        edges=sorted(edges_by_key.values(), key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=[],
        generated_at=ts,
    )


def collect(
    context: str | None = None,
    timeframe: str = "2h",
    raw_dir: str | Path | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Collect a Dynatrace snapshot from live dtctl or a recorded raw JSON directory."""
    raw = (
        load_raw_json(raw_dir, "dynatrace.json")
        if raw_dir
        else get(context=context, timeframe=timeframe)
    )
    return transform(raw, scope=context, observed_at=observed_at)
