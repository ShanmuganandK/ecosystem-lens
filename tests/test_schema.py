"""Brick 0: the fixture must satisfy the schema and the graph-wide rules in docs/DATA_MODEL.md."""

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads((ROOT / "schema/graph.schema.json").read_text())
LAYER_OF_SOURCE = {"aws": "infra", "k8s": "workload", "dynatrace": "runtime", "gitlab": "delivery"}


def load_fixture(name="tiny.json"):
    return json.loads((ROOT / "fixtures" / name).read_text())


def schema_errors(snapshot):
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    return [e.message for e in validator.iter_errors(snapshot)]


def graph_errors(snapshot):
    """Rules JSON Schema cannot express (DATA_MODEL.md, 'Checks beyond JSON Schema')."""
    errors = []
    nodes = {}
    for node in snapshot["nodes"]:
        if node["id"] in nodes:
            errors.append(f"duplicate node id {node['id']}")
        nodes[node["id"]] = node
        if node["id"].split(":", 1)[0] != node["source"]:
            errors.append(f"id prefix does not match source: {node['id']}")

    seen = set()
    for edge in snapshot["edges"]:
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

    collected_layers = {LAYER_OF_SOURCE[run["source"]] for run in snapshot["sources"]}
    for gap in snapshot["gaps"]:
        if gap["node"] not in nodes:
            errors.append(f"gap points at unknown node {gap['node']}")
        if gap["missing_layer"] not in collected_layers:
            errors.append(f"gap for a layer that was not collected: {gap['missing_layer']}")
    return errors


def test_schema_is_valid_draft_2020_12():
    Draft202012Validator.check_schema(SCHEMA)


def test_tiny_fixture_validates_against_schema():
    assert schema_errors(load_fixture()) == []


def test_tiny_fixture_passes_graph_rules():
    assert graph_errors(load_fixture()) == []


def test_tiny_fixture_has_the_agreed_contents():
    kinds = [n["kind"] for n in load_fixture()["nodes"]]
    expected = {"Account": 1, "VPC": 1, "AvailabilityZone": 2, "EC2Instance": 2, "Node": 2,
                "Namespace": 1, "Deployment": 2, "Pod": 4, "LoadBalancer": 1}
    assert {k: kinds.count(k) for k in expected} == expected


# Negative cases: prove the checks actually reject bad snapshots.

def mutate(fn):
    snapshot = copy.deepcopy(load_fixture())
    fn(snapshot)
    return snapshot


@pytest.mark.parametrize("change", [
    pytest.param(lambda s: s["nodes"][0].update(layer="runtime"), id="aws node in wrong layer"),
    pytest.param(lambda s: s["nodes"][0].update(source="join"), id="node with source join"),
    pytest.param(lambda s: s["nodes"][0].update(id="ec2-without-prefix"), id="bad id format"),
    pytest.param(lambda s: s["nodes"][0].pop("observed_at"), id="missing observed_at"),
    pytest.param(lambda s: s["nodes"][0].update(observed_at="yesterday"), id="non-timestamp"),
    pytest.param(lambda s: s["nodes"][0].update(observed_at="2026-13-45T99:00:00Z"), id="impossible date"),
    pytest.param(lambda s: s["edges"][0].update(confidence="probably"), id="bad confidence"),
    pytest.param(lambda s: s["edges"][0].update(type="LIKES"), id="unknown edge type"),
    pytest.param(lambda s: s["nodes"][0].update(secret="x"), id="unknown node field"),
])
def test_schema_rejects(change):
    assert schema_errors(mutate(change)) != []


@pytest.mark.parametrize("change", [
    pytest.param(lambda s: s["nodes"].append(dict(s["nodes"][0])), id="duplicate node id"),
    pytest.param(lambda s: s["edges"][0].update(to="aws:vpc:vpc-missing"), id="dangling edge"),
    pytest.param(lambda s: s["edges"][-1].update(source="k8s"), id="join edge not marked join"),
    pytest.param(lambda s: s["edges"][0].update(source="join"), id="same-layer edge marked join"),
    pytest.param(lambda s: s["edges"].append(dict(s["edges"][0])), id="duplicate edge"),
    pytest.param(lambda s: s["nodes"][0].update(id="k8s:account:123456789012"), id="prefix vs source"),
    pytest.param(lambda s: s["gaps"].append({"node": "k8s:deployment:kind-lens/shop/cart",
                                             "missing_layer": "runtime", "reason": "not instrumented"}),
                 id="gap for uncollected layer"),
])
def test_graph_rules_reject(change):
    assert graph_errors(mutate(change)) != []
