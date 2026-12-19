"""Tests for cross-layer joining, gap detection, view filtering, and snapshot diffing."""

import copy
from pathlib import Path

import pytest

from collectors import aws, dynatrace, gitlab, k8s
from lens.diff import diff_snapshots, format_diff
from lens.join import join_snapshot
from lens.model import merge_snapshots
from lens.validate import validate_snapshot
from lens.views import filter_snapshot

RAW_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "raw"
FIXED_TS = "2026-12-19T09:00:00Z"


def build_full_joined():
    snaps = [
        aws.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS),
        k8s.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS),
        dynatrace.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS),
        gitlab.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS),
    ]
    return join_snapshot(merge_snapshots(snaps, generated_at=FIXED_TS), generated_at=FIXED_TS)


def test_full_four_source_join_and_gaps():
    joined = build_full_joined()
    assert validate_snapshot(joined) == []

    edges = {(e["from"], e["type"], e["to"]): e for e in joined["edges"]}

    # Exact AWS joins
    e_node = edges[("k8s:node:kind-lens/ip-10-0-1-5", "IS", "aws:ec2:i-0aaa111111111111a")]
    assert e_node["source"] == "join" and e_node["confidence"] == "exact"

    lb_id = "aws:lb:arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/net/shop-nlb/0abc123def"
    assert edges[("k8s:service:kind-lens/shop/checkout", "EXPOSED_BY", lb_id)]["confidence"] == "exact"
    assert edges[("k8s:ingress:kind-lens/shop/shop-ingress", "EXPOSED_BY", lb_id)]["confidence"] == "exact"

    # Inferred Dynatrace join (cluster+namespace+workload)
    e_dt = edges[("k8s:deployment:kind-lens/shop/checkout", "IS", "dynatrace:service:SERVICE-CHECKOUT1")]
    assert e_dt["source"] == "join" and e_dt["confidence"] == "inferred"

    # Exact GitLab digest join + inferred tag join
    e_gl_exact = edges[("k8s:deployment:kind-lens/shop/checkout", "BUILT_FROM", "gitlab:image:sha256:1111")]
    assert e_gl_exact["source"] == "join" and e_gl_exact["confidence"] == "exact"

    e_gl_tag = edges[
        ("k8s:deployment:kind-lens/shop/cart", "BUILT_FROM", "gitlab:image:registry.gitlab.com/acme/cart:v1.2.0")
    ]
    assert e_gl_tag["source"] == "join" and e_gl_tag["confidence"] == "inferred"

    # cart has no Dynatrace service -> runtime gap
    gap_keys = {(g["node"], g["missing_layer"]) for g in joined["gaps"]}
    assert ("k8s:deployment:kind-lens/shop/cart", "runtime") in gap_keys
    assert ("k8s:deployment:kind-lens/shop/checkout", "runtime") not in gap_keys


def test_no_gaps_for_uncollected_layers():
    k8s_only = k8s.collect(raw_dir=RAW_DIR, observed_at=FIXED_TS)
    joined = join_snapshot(k8s_only, generated_at=FIXED_TS)
    assert validate_snapshot(joined) == []
    assert joined["gaps"] == []


def test_view_filter_and_focus_depth():
    joined = build_full_joined()

    infra = filter_snapshot(joined, view="infra")
    assert validate_snapshot(infra) == []
    assert infra["nodes"] and all(n["layer"] == "infra" for n in infra["nodes"])

    focused = filter_snapshot(joined, view="all", focus="k8s:service:kind-lens/shop/checkout", depth=1)
    assert validate_snapshot(focused) == []
    ids = {n["id"] for n in focused["nodes"]}
    assert "k8s:service:kind-lens/shop/checkout" in ids
    assert "k8s:pod:kind-lens/shop/checkout-7d9f-a1" in ids
    assert "gitlab:project:101" not in ids

    with pytest.raises(ValueError):
        filter_snapshot(joined, view="bogus")


def test_diff_snapshots_detects_node_edge_and_gap_changes():
    before = build_full_joined()
    after = copy.deepcopy(before)
    target_pod = "k8s:pod:kind-lens/shop/cart-5c4b-d4"
    after["nodes"] = [n for n in after["nodes"] if n["id"] != target_pod]
    after["edges"] = [
        e for e in after["edges"]
        if target_pod not in (e["from"], e["to"])
    ]
    for node in after["nodes"]:
        if node["id"] == "k8s:deployment:kind-lens/shop/cart":
            node["attrs"]["replicas"] = 1

    diff = diff_snapshots(before, after)
    assert diff["removed_nodes"] == ["k8s:pod:kind-lens/shop/cart-5c4b-d4"]
    assert "k8s:deployment:kind-lens/shop/cart" in diff["changed_nodes"]
    assert diff["removed_edges"]
    assert "cart-5c4b-d4" in format_diff(diff)
    assert format_diff(diff_snapshots(before, before)) == "No differences."
