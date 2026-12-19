"""Unit tests for all four read-only CLI collectors."""

import json
from pathlib import Path
from unittest.mock import patch

from collectors import aws, dynatrace, gitlab, k8s
from lens.validate import validate_snapshot

RAW_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "raw"
FIXED_TS = "2026-12-19T09:00:00Z"


def test_aws_collector_fixture_is_valid():
    snap = aws.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS)
    assert validate_snapshot(snap) == []
    kinds = {n["kind"] for n in snap["nodes"]}
    assert kinds == {"Account", "VPC", "AvailabilityZone", "Subnet", "EC2Instance", "LoadBalancer"}
    assert all(e["source"] == "aws" and e["type"] == "CONTAINS" for e in snap["edges"])


def test_k8s_collector_fixture_is_valid_and_strips_secrets():
    snap = k8s.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS)
    assert validate_snapshot(snap) == []

    serialized = json.dumps(snap)
    for forbidden in ("super-secret-value", "another-secret-token", "DB_PASSWORD", "API_TOKEN"):
        assert forbidden not in serialized

    # Cluster-prefixed IDs (ADR-002)
    node_ids = {n["id"] for n in snap["nodes"]}
    assert "k8s:cluster:kind-lens" in node_ids
    assert "k8s:pod:kind-lens/shop/checkout-7d9f-a1" in node_ids
    assert "k8s:deployment:kind-lens/shop/checkout" in node_ids
    assert "k8s:ingress:kind-lens/shop/shop-ingress" in node_ids

    # ReplicaSets collapsed into Deployment OWNS Pod
    assert all(n["kind"] != "ReplicaSet" for n in snap["nodes"])
    owns_edges = {(e["from"], e["to"]) for e in snap["edges"] if e["type"] == "OWNS"}
    assert ("k8s:deployment:kind-lens/shop/checkout", "k8s:pod:kind-lens/shop/checkout-7d9f-a1") in owns_edges
    assert ("k8s:deployment:kind-lens/shop/cart", "k8s:pod:kind-lens/shop/cart-5c4b-d4") in owns_edges

    # Empty selector service selects nothing
    empty_svc_selects = [
        e for e in snap["edges"]
        if e["from"] == "k8s:service:kind-lens/shop/headless-empty" and e["type"] == "SELECTS"
    ]
    assert empty_svc_selects == []

    # Ingress selects checkout service
    ing_selects = [
        e for e in snap["edges"]
        if e["from"] == "k8s:ingress:kind-lens/shop/shop-ingress" and e["type"] == "SELECTS"
    ]
    assert len(ing_selects) == 1
    assert ing_selects[0]["to"] == "k8s:service:kind-lens/shop/checkout"


def test_dynatrace_collector_fixture_is_valid():
    snap = dynatrace.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS)
    assert validate_snapshot(snap) == []
    assert len(snap["nodes"]) == 2
    assert len(snap["edges"]) == 1
    edge = snap["edges"][0]
    assert edge["type"] == "CALLS"
    assert edge["source"] == "dynatrace"
    assert edge["attrs"]["avg_latency_ms"] == 42.5
    assert edge["attrs"]["error_rate"] == 0.002


def test_gitlab_collector_fixture_is_valid():
    snap = gitlab.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS)
    assert validate_snapshot(snap) == []
    kinds = {n["kind"] for n in snap["nodes"]}
    assert kinds == {"Project", "Pipeline", "Commit", "Image"}
    built_from = {(e["from"], e["to"]) for e in snap["edges"] if e["type"] == "BUILT_FROM"}
    assert ("gitlab:pipeline:501", "gitlab:commit:abc123def456") in built_from
    assert ("gitlab:image:sha256:1111", "gitlab:pipeline:501") in built_from
    assert ("gitlab:image:registry.gitlab.com/acme/cart:v1.2.0", "gitlab:pipeline:502") in built_from


def test_collectors_get_invokes_only_read_only_commands():
    aws_calls = []

    def fake_aws(cmd, **_kwargs):
        aws_calls.append(cmd)
        if "get-caller-identity" in cmd:
            return {"Account": "123456789012"}
        if "describe-vpcs" in cmd:
            return {"Vpcs": []}
        if "describe-subnets" in cmd:
            return {"Subnets": []}
        if "describe-instances" in cmd:
            return {"Reservations": []}
        if "describe-load-balancers" in cmd:
            return {"LoadBalancers": []}
        raise AssertionError(f"unexpected aws cmd: {cmd}")

    with patch.object(aws, "run_cli", side_effect=fake_aws):
        raw = aws.get(region="us-east-1", profile="readonly")
    assert raw["caller_identity"]["Account"] == "123456789012"
    assert len(aws_calls) == 5
    assert all("--region" in c and "--profile" in c for c in aws_calls)

    k8s_calls = []

    def fake_k8s(cmd, expect_json=True, **_kwargs):
        k8s_calls.append(cmd)
        if "current-context" in cmd:
            return "test-cluster"
        if "version" in cmd:
            return {"serverVersion": {"gitVersion": "v1.31.0"}}
        return {"items": []}

    with patch.object(k8s, "run_cli", side_effect=fake_k8s):
        k8s.get(namespace="shop")
    flat_k8s = [" ".join(c) for c in k8s_calls]
    assert not any("secret" in s.lower() or "configmap" in s.lower() for s in flat_k8s)

    dt_calls = []

    def fake_dt(cmd, **_kwargs):
        dt_calls.append(cmd)
        return {"records": []}

    with patch.object(dynatrace, "run_cli", side_effect=fake_dt):
        dynatrace.get(context="sandbox-dt")
    assert dt_calls[0][:2] == ["dtctl", "query"]
    assert "-o" in dt_calls[0] and "json" in dt_calls[0]

    gl_calls = []

    def fake_gl(cmd, **_kwargs):
        gl_calls.append(cmd)
        if cmd[2].startswith("projects?"):
            return [{"id": 101, "path_with_namespace": "acme/checkout"}]
        return []

    with patch.object(gitlab, "run_cli", side_effect=fake_gl):
        gitlab.get(hostname="gitlab.example.com")
    assert all(c[:2] == ["glab", "api"] for c in gl_calls)
    assert not any("variable" in " ".join(c).lower() or "token" in " ".join(c).lower() for c in gl_calls)
