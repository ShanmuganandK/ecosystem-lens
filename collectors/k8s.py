"""Kubernetes read-only kubectl collector.

Guardrail: NEVER fetches Secrets or ConfigMaps, and NEVER reads container env,
envFrom, command, or args fields into snapshot attributes.
Cluster-prefixed IDs follow docs/adr/ADR-002-k8s-cluster-prefixed-ids.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lens.model import make_edge, make_node, make_snapshot, utc_now

from .base import CollectorError, load_raw_json, run_cli


def _kubectl_base(context: str | None = None) -> list[str]:
    cmd = ["kubectl"]
    if context:
        cmd.extend(["--context", context])
    return cmd


def _scope_args(namespace: str | None = None) -> list[str]:
    return ["-n", namespace] if namespace else ["-A"]


def get(context: str | None = None, namespace: str | None = None) -> dict[str, Any]:
    """Fetch raw Kubernetes object lists via read-only kubectl commands."""
    base = _kubectl_base(context=context)
    scope = _scope_args(namespace=namespace)
    cluster = context or str(run_cli([*base, "config", "current-context"], expect_json=False))

    version_info: dict[str, Any] = {}
    try:
        version_info = run_cli([*base, "version", "-o", "json"])
    except CollectorError:
        version_info = {}

    if namespace:
        ns_obj = run_cli([*base, "get", "namespace", namespace, "-o", "json"])
        namespaces = {"items": [ns_obj]}
    else:
        namespaces = run_cli([*base, "get", "namespaces", "-o", "json"])

    return {
        "cluster": cluster,
        "version": version_info,
        "nodes": run_cli([*base, "get", "nodes", "-o", "json"]),
        "namespaces": namespaces,
        "deployments": run_cli([*base, "get", "deployments", *scope, "-o", "json"]),
        "replicasets": run_cli([*base, "get", "replicasets", *scope, "-o", "json"]),
        "pods": run_cli([*base, "get", "pods", *scope, "-o", "json"]),
        "services": run_cli([*base, "get", "services", *scope, "-o", "json"]),
        "ingresses": run_cli([*base, "get", "ingresses", *scope, "-o", "json"]),
    }


def _container_images(pod_spec: dict[str, Any] | None) -> list[str]:
    images: list[str] = []
    if not isinstance(pod_spec, dict):
        return images
    for container in pod_spec.get("containers") or []:
        if isinstance(container, dict) and container.get("image"):
            img = str(container["image"])
            if img not in images:
                images.append(img)
    return images


def _lb_hostnames(status: dict[str, Any] | None) -> list[str]:
    hosts: list[str] = []
    ingress_entries = (status or {}).get("loadBalancer", {}).get("ingress") or []
    for entry in ingress_entries:
        if isinstance(entry, dict) and entry.get("hostname"):
            host = str(entry["hostname"])
            if host not in hosts:
                hosts.append(host)
    return hosts


def _labels_match(selector: dict[str, str], labels: dict[str, str]) -> bool:
    if not selector:
        return False
    return all(labels.get(k) == v for k, v in selector.items())


def transform(
    raw: dict[str, Any],
    cluster: str | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Transform raw kubectl JSON lists into an Ecosystem Lens snapshot."""
    ts = observed_at or utc_now()
    cluster_name = cluster or str(raw.get("cluster") or "unknown-cluster")
    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add_node(node: dict[str, Any]) -> None:
        nodes_by_id[node["id"]] = node

    def add_edge(
        from_id: str,
        to_id: str,
        edge_type: str,
        attrs: dict[str, Any] | None = None,
    ) -> None:
        if from_id in nodes_by_id and to_id in nodes_by_id:
            edges_by_key[(from_id, edge_type, to_id)] = make_edge(
                from_id, to_id, edge_type, source="k8s", confidence="exact", attrs=attrs
            )

    # Cluster node
    cluster_id = f"k8s:cluster:{cluster_name}"
    cluster_attrs: dict[str, Any] = {}
    git_version = raw.get("version", {}).get("serverVersion", {}).get("gitVersion")
    if git_version:
        cluster_attrs["version"] = str(git_version)
    add_node(make_node(cluster_id, "Cluster", "k8s", attrs=cluster_attrs, observed_at=ts))

    # Nodes
    node_ids_by_name: dict[str, str] = {}
    for item in raw.get("nodes", {}).get("items", []):
        name = item.get("metadata", {}).get("name")
        if not name:
            continue
        nid = f"k8s:node:{cluster_name}/{name}"
        spec = item.get("spec", {})
        attrs: dict[str, Any] = {"name": name}
        if spec.get("providerID"):
            attrs["provider_id"] = str(spec["providerID"])
        for addr in item.get("status", {}).get("addresses") or []:
            if isinstance(addr, dict) and addr.get("type") == "InternalIP" and addr.get("address"):
                attrs["internal_ip"] = str(addr["address"])
                break
        add_node(make_node(nid, "Node", "k8s", attrs=attrs, observed_at=ts))
        node_ids_by_name[name] = nid
        add_edge(cluster_id, nid, "CONTAINS")

    # Namespaces
    def ensure_namespace(ns_name: str) -> str:
        ns_id = f"k8s:namespace:{cluster_name}/{ns_name}"
        if ns_id not in nodes_by_id:
            add_node(make_node(ns_id, "Namespace", "k8s", attrs={}, observed_at=ts))
            add_edge(cluster_id, ns_id, "CONTAINS")
        return ns_id

    for item in raw.get("namespaces", {}).get("items", []):
        ns_name = item.get("metadata", {}).get("name")
        if ns_name:
            ensure_namespace(ns_name)

    # ReplicaSet -> owning Deployment lookup (ReplicaSets are collapsed)
    rs_to_deployment: dict[tuple[str, str], str] = {}
    for rs in raw.get("replicasets", {}).get("items", []):
        meta = rs.get("metadata", {})
        ns = meta.get("namespace")
        rs_name = meta.get("name")
        if not ns or not rs_name:
            continue
        for owner in meta.get("ownerReferences") or []:
            if isinstance(owner, dict) and owner.get("kind") == "Deployment" and owner.get("name"):
                rs_to_deployment[(ns, rs_name)] = f"k8s:deployment:{cluster_name}/{ns}/{owner['name']}"
                break

    # Deployments
    for dep in raw.get("deployments", {}).get("items", []):
        meta = dep.get("metadata", {})
        ns = meta.get("namespace")
        name = meta.get("name")
        if not ns or not name:
            continue
        ns_id = ensure_namespace(ns)
        dep_id = f"k8s:deployment:{cluster_name}/{ns}/{name}"
        spec = dep.get("spec", {})
        pod_spec = spec.get("template", {}).get("spec", {})
        images = _container_images(pod_spec)
        attrs = {"name": name}
        if meta.get("uid"):
            attrs["uid"] = str(meta["uid"])
        if spec.get("replicas") is not None:
            attrs["replicas"] = spec["replicas"]
        if images:
            attrs["image"] = images[0]
            attrs["images"] = images
        add_node(make_node(dep_id, "Deployment", "k8s", attrs=attrs, observed_at=ts))
        add_edge(ns_id, dep_id, "CONTAINS")

    # Pods (track labels for Service selectors)
    pod_records: list[tuple[str, str, dict[str, str]]] = []
    pod_owner_edges: list[tuple[str, str]] = []
    pod_node_edges: list[tuple[str, str]] = []

    for pod in raw.get("pods", {}).get("items", []):
        meta = pod.get("metadata", {})
        ns = meta.get("namespace")
        name = meta.get("name")
        if not ns or not name:
            continue
        ensure_namespace(ns)
        pod_id = f"k8s:pod:{cluster_name}/{ns}/{name}"
        spec = pod.get("spec", {})
        status = pod.get("status", {})
        images = _container_images(spec)
        attrs = {"name": name}
        if meta.get("uid"):
            attrs["uid"] = str(meta["uid"])
        if status.get("phase"):
            attrs["phase"] = str(status["phase"])
        if images:
            attrs["images"] = images
        add_node(make_node(pod_id, "Pod", "k8s", attrs=attrs, observed_at=ts))
        labels = {str(k): str(v) for k, v in (meta.get("labels") or {}).items()}
        pod_records.append((pod_id, ns, labels))

        for owner in meta.get("ownerReferences") or []:
            if not isinstance(owner, dict):
                continue
            okind = owner.get("kind")
            oname = owner.get("name")
            if okind == "ReplicaSet" and oname:
                dep_id = rs_to_deployment.get((ns, oname))
                if dep_id:
                    pod_owner_edges.append((dep_id, pod_id))
                    break
            elif okind == "Deployment" and oname:
                pod_owner_edges.append((f"k8s:deployment:{cluster_name}/{ns}/{oname}", pod_id))
                break

        node_name = spec.get("nodeName")
        if node_name and node_name in node_ids_by_name:
            pod_node_edges.append((pod_id, node_ids_by_name[node_name]))

    # Services
    svc_select_edges: list[tuple[str, str]] = []
    for svc in raw.get("services", {}).get("items", []):
        meta = svc.get("metadata", {})
        ns = meta.get("namespace")
        name = meta.get("name")
        if not ns or not name:
            continue
        ns_id = ensure_namespace(ns)
        svc_id = f"k8s:service:{cluster_name}/{ns}/{name}"
        spec = svc.get("spec", {})
        hosts = _lb_hostnames(svc.get("status"))
        ports = [
            p.get("port")
            for p in (spec.get("ports") or [])
            if isinstance(p, dict) and p.get("port") is not None
        ]
        attrs = {"name": name}
        if spec.get("type"):
            attrs["type"] = str(spec["type"])
        if ports:
            attrs["ports"] = ports
        if hosts:
            attrs["lb_hostname"] = hosts[0]
            if len(hosts) > 1:
                attrs["lb_hostnames"] = hosts
        add_node(make_node(svc_id, "Service", "k8s", attrs=attrs, observed_at=ts))
        add_edge(ns_id, svc_id, "CONTAINS")

        selector = {str(k): str(v) for k, v in (spec.get("selector") or {}).items()}
        if selector:
            for pod_id, pod_ns, pod_labels in pod_records:
                if pod_ns == ns and _labels_match(selector, pod_labels):
                    svc_select_edges.append((svc_id, pod_id))

    # Ingresses
    ing_select_edges: list[tuple[str, str]] = []
    for ing in raw.get("ingresses", {}).get("items", []):
        meta = ing.get("metadata", {})
        ns = meta.get("namespace")
        name = meta.get("name")
        if not ns or not name:
            continue
        ns_id = ensure_namespace(ns)
        ing_id = f"k8s:ingress:{cluster_name}/{ns}/{name}"
        spec = ing.get("spec", {})
        lb_hosts = _lb_hostnames(ing.get("status"))
        rule_hosts: list[str] = []
        for rule in spec.get("rules") or []:
            if not isinstance(rule, dict):
                continue
            if rule.get("host"):
                rule_hosts.append(str(rule["host"]))
            for path in rule.get("http", {}).get("paths") or []:
                svc_name = (
                    path.get("backend", {}).get("service", {}).get("name")
                    or path.get("backend", {}).get("serviceName")
                )
                if svc_name:
                    ing_select_edges.append((ing_id, f"k8s:service:{cluster_name}/{ns}/{svc_name}"))
        attrs = {"name": name}
        if rule_hosts:
            attrs["hosts"] = rule_hosts
        if lb_hosts:
            attrs["lb_hostname"] = lb_hosts[0]
            if len(lb_hosts) > 1:
                attrs["lb_hostnames"] = lb_hosts
        add_node(make_node(ing_id, "Ingress", "k8s", attrs=attrs, observed_at=ts))
        add_edge(ns_id, ing_id, "CONTAINS")

    for dep_id, pod_id in pod_owner_edges:
        add_edge(dep_id, pod_id, "OWNS")
    for pod_id, node_id in pod_node_edges:
        add_edge(pod_id, node_id, "RUNS_ON", attrs={"key": "spec.nodeName"})
    for svc_id, pod_id in svc_select_edges:
        add_edge(svc_id, pod_id, "SELECTS")
    for ing_id, svc_id in ing_select_edges:
        add_edge(ing_id, svc_id, "SELECTS")

    return make_snapshot(
        sources=[{"source": "k8s", "collected_at": ts, "scope": cluster_name}],
        nodes=sorted(nodes_by_id.values(), key=lambda n: n["id"]),
        edges=sorted(edges_by_key.values(), key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=[],
        generated_at=ts,
    )


def collect(
    context: str | None = None,
    namespace: str | None = None,
    raw_dir: str | Path | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Collect a Kubernetes snapshot from live kubectl or a recorded raw JSON directory."""
    raw = load_raw_json(raw_dir, "k8s.json") if raw_dir else get(context=context, namespace=namespace)
    return transform(raw, cluster=context, observed_at=observed_at)
