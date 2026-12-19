"""Deterministic cross-layer join engine and gap detection."""

from __future__ import annotations

import copy
import re
from typing import Any

from .model import make_edge, make_gap, make_snapshot, utc_now

_INSTANCE_ID_RE = re.compile(r"\b(i-[0-9a-f]{8,17})\b")
_DIGEST_RE = re.compile(r"(sha256:[0-9a-fA-F]{4,64})")


def _norm_host(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().rstrip(".").lower()
    return cleaned or None


def _norm_tag(image_ref: str) -> str:
    """Normalize an image ref without digest to repository:tag."""
    ref = image_ref.split("@", 1)[0].strip().lower()
    last_slash = ref.rfind("/")
    last_colon = ref.rfind(":")
    if last_colon > last_slash:
        return ref
    return f"{ref}:latest"


def _extract_digest(image_ref: str) -> str | None:
    match = _DIGEST_RE.search(image_ref)
    if not match:
        return None
    return match.group(1).lower()


def _node_images(node: dict[str, Any]) -> list[str]:
    attrs = node.get("attrs", {})
    imgs: list[str] = []
    raw_list = attrs.get("images")
    if isinstance(raw_list, list):
        imgs.extend(str(item) for item in raw_list if item)
    single = attrs.get("image")
    if isinstance(single, str) and single and single not in imgs:
        imgs.append(single)
    return imgs


def _hostnames(node: dict[str, Any]) -> list[str]:
    attrs = node.get("attrs", {})
    found: list[str] = []
    raw_list = attrs.get("lb_hostnames")
    if isinstance(raw_list, list):
        for item in raw_list:
            host = _norm_host(str(item))
            if host and host not in found:
                found.append(host)
    single = _norm_host(attrs.get("lb_hostname"))
    if single and single not in found:
        found.append(single)
    return found


def join_snapshot(snapshot: dict[str, Any], generated_at: str | None = None) -> dict[str, Any]:
    """Add deterministic cross-layer join edges and gap markers to a snapshot.

    Never mutates the input snapshot. Always keeps cross-layer edges with
    `source="join"`. Emits gaps only for layers whose source appears in `sources`.
    """
    sources = copy.deepcopy(snapshot.get("sources", []))
    nodes = copy.deepcopy(snapshot.get("nodes", []))
    edges_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for edge in snapshot.get("edges", []):
        key = (edge["from"], edge["type"], edge["to"])
        edges_by_key[key] = copy.deepcopy(edge)

    gaps_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for gap in snapshot.get("gaps", []):
        gaps_by_key[(gap["node"], gap["missing_layer"])] = copy.deepcopy(gap)

    collected_sources = {run["source"] for run in sources}

    def add_join(
        from_id: str,
        to_id: str,
        edge_type: str,
        confidence: str,
        match_key: str,
    ) -> None:
        key = (from_id, edge_type, to_id)
        new_edge = make_edge(
            from_id,
            to_id,
            edge_type,
            source="join",
            confidence=confidence,
            attrs={"key": match_key},
        )
        prev = edges_by_key.get(key)
        if prev is None or (prev["confidence"] != "exact" and confidence == "exact"):
            edges_by_key[key] = new_edge

    def add_gap(node_id: str, missing_layer: str, reason: str) -> None:
        key = (node_id, missing_layer)
        if key not in gaps_by_key:
            gaps_by_key[key] = make_gap(node_id, missing_layer, reason)

    # Index nodes by (source, kind)
    ec2_by_id: dict[str, dict[str, Any]] = {}
    ec2_by_private_ip: dict[str, list[dict[str, Any]]] = {}
    lb_by_dns: dict[str, list[dict[str, Any]]] = {}
    k8s_nodes: list[dict[str, Any]] = []
    k8s_services: list[dict[str, Any]] = []
    k8s_ingresses: list[dict[str, Any]] = []
    k8s_deployments: list[dict[str, Any]] = []
    k8s_pods: list[dict[str, Any]] = []
    dt_services: list[dict[str, Any]] = []
    dt_by_uid: dict[str, list[dict[str, Any]]] = {}
    dt_by_workload: dict[tuple[str, str], list[dict[str, Any]]] = {}
    gl_by_digest: dict[str, list[dict[str, Any]]] = {}
    gl_by_tag: dict[str, list[dict[str, Any]]] = {}

    for node in nodes:
        src, kind, attrs = node["source"], node["kind"], node.get("attrs", {})
        if src == "aws" and kind == "EC2Instance":
            ec2_by_id[node["id"]] = node
            pip = attrs.get("private_ip")
            if pip:
                ec2_by_private_ip.setdefault(str(pip), []).append(node)
        elif src == "aws" and kind == "LoadBalancer":
            dns = _norm_host(attrs.get("dns_name"))
            if dns:
                lb_by_dns.setdefault(dns, []).append(node)
        elif src == "k8s":
            if kind == "Node":
                k8s_nodes.append(node)
            elif kind == "Service":
                k8s_services.append(node)
            elif kind == "Ingress":
                k8s_ingresses.append(node)
            elif kind == "Deployment":
                k8s_deployments.append(node)
            elif kind == "Pod":
                k8s_pods.append(node)
        elif src == "dynatrace" and kind == "Service":
            dt_services.append(node)
            uid = attrs.get("k8s_workload_uid")
            if uid:
                dt_by_uid.setdefault(str(uid), []).append(node)
            ns = attrs.get("k8s_namespace")
            wl = attrs.get("k8s_workload")
            if ns and wl:
                dt_by_workload.setdefault((str(ns), str(wl)), []).append(node)
        elif src == "gitlab" and kind == "Image":
            digest = attrs.get("digest")
            if digest:
                gl_by_digest.setdefault(str(digest).lower(), []).append(node)
            id_digest = _extract_digest(node["id"])
            if id_digest:
                gl_by_digest.setdefault(id_digest, []).append(node)
            location = attrs.get("location")
            if location:
                gl_by_tag.setdefault(_norm_tag(str(location)), []).append(node)
            repo = attrs.get("repository")
            tag = attrs.get("tag")
            if repo and tag:
                gl_by_tag.setdefault(_norm_tag(f"{repo}:{tag}"), []).append(node)

    # 1. K8s Node IS AWS EC2Instance
    for knode in k8s_nodes:
        attrs = knode.get("attrs", {})
        matched = False
        provider_id = str(attrs.get("provider_id") or "")
        inst_match = _INSTANCE_ID_RE.search(provider_id)
        if inst_match:
            target = f"aws:ec2:{inst_match.group(1)}"
            if target in ec2_by_id:
                add_join(knode["id"], target, "IS", "exact", "spec.providerID")
                matched = True
        if not matched:
            internal_ip = attrs.get("internal_ip")
            if internal_ip:
                candidates = ec2_by_private_ip.get(str(internal_ip), [])
                if len(candidates) == 1:
                    add_join(knode["id"], candidates[0]["id"], "IS", "inferred", "internal_ip==private_ip")
                    matched = True
        if not matched and any(e["from"] == knode["id"] and e["type"] == "IS" and e["to"].startswith("aws:ec2:") for e in edges_by_key.values()):
            matched = True
        if not matched and "aws" in collected_sources:
            add_gap(knode["id"], "infra", "no infra match: EC2 instance not found for node")

    # 2. K8s Service / Ingress EXPOSED_BY AWS LoadBalancer
    for workload_node in (*k8s_services, *k8s_ingresses):
        hosts = _hostnames(workload_node)
        matched = False
        for host in hosts:
            for lb in lb_by_dns.get(host, []):
                key_name = (
                    "status.loadBalancer.ingress[0].hostname"
                    if workload_node["kind"] == "Service"
                    else "status.loadBalancer.ingress[].hostname"
                )
                add_join(workload_node["id"], lb["id"], "EXPOSED_BY", "exact", key_name)
                matched = True
        if not matched and any(
            e["from"] == workload_node["id"] and e["type"] == "EXPOSED_BY" and e["to"].startswith("aws:lb:")
            for e in edges_by_key.values()
        ):
            matched = True
        is_lb_svc = workload_node["kind"] == "Service" and workload_node.get("attrs", {}).get("type") == "LoadBalancer"
        if not matched and "aws" in collected_sources and hosts and (is_lb_svc or workload_node["kind"] == "Ingress"):
            add_gap(workload_node["id"], "infra", "no infra match: AWS load balancer not found for hostname")

    # 3. K8s Deployment IS Dynatrace Service
    for dep in k8s_deployments:
        attrs = dep.get("attrs", {})
        parts = dep["id"].split(":", 2)[2].split("/")
        cluster = parts[0] if len(parts) == 3 else ""
        namespace = parts[1] if len(parts) == 3 else ""
        name = parts[2] if len(parts) == 3 else ""
        matched = False

        uid = attrs.get("uid")
        if uid and str(uid) in dt_by_uid:
            for svc in dt_by_uid[str(uid)]:
                add_join(dep["id"], svc["id"], "IS", "exact", "k8s_workload_uid")
                matched = True

        if not matched and namespace and name:
            for svc in dt_by_workload.get((namespace, name), []):
                svc_cluster = svc.get("attrs", {}).get("k8s_cluster")
                if svc_cluster and cluster and str(svc_cluster) != cluster:
                    continue
                add_join(dep["id"], svc["id"], "IS", "inferred", "cluster+namespace+workload")
                matched = True

        if not matched and any(
            e["from"] == dep["id"] and e["type"] == "IS" and e["to"].startswith("dynatrace:service:")
            for e in edges_by_key.values()
        ):
            matched = True

        if not matched and "dynatrace" in collected_sources:
            add_gap(dep["id"], "runtime", "no runtime data: not instrumented or no observed traffic")

    # 4. K8s Deployment / Pod BUILT_FROM GitLab Image
    for node in (*k8s_deployments, *k8s_pods):
        images = _node_images(node)
        if not images:
            continue
        matched = False
        for img_ref in images:
            digest = _extract_digest(img_ref)
            if digest and digest in gl_by_digest:
                for gl_img in gl_by_digest[digest]:
                    add_join(node["id"], gl_img["id"], "BUILT_FROM", "exact", "image_digest")
                    matched = True
                continue
            tag_key = _norm_tag(img_ref)
            if tag_key in gl_by_tag:
                for gl_img in gl_by_tag[tag_key]:
                    add_join(node["id"], gl_img["id"], "BUILT_FROM", "inferred", "image_tag")
                    matched = True
        if not matched and node["kind"] == "Deployment" and "gitlab" in collected_sources:
            add_gap(node["id"], "delivery", "no delivery data: image not matched in GitLab registry")

    return make_snapshot(
        sources=sources,
        nodes=sorted(nodes, key=lambda n: n["id"]),
        edges=sorted(edges_by_key.values(), key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=sorted(gaps_by_key.values(), key=lambda g: (g["node"], g["missing_layer"])),
        generated_at=generated_at or utc_now(),
    )
