"""Brick 0: the fixture must satisfy the schema and the graph-wide rules in docs/DATA_MODEL.md."""

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from lens.validate import get_schema, graph_errors, schema_errors

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = get_schema()


def load_fixture(name="tiny.json"):
    return json.loads((ROOT / "fixtures" / name).read_text())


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
