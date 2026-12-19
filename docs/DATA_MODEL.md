# Data model

Every source writes the same shapes. The contract is `schema/graph.schema.json`; this document explains it.

## Snapshot

```json
{
  "schema_version": "0.1",
  "generated_at": "2026-12-19T09:00:00Z",
  "sources": [{"source": "k8s", "collected_at": "2026-12-19T09:00:00Z", "scope": "kind-lens"}],
  "nodes": [],
  "edges": [],
  "gaps": []
}
```

`sources` records which sources were collected in this snapshot. A gap can only be reported against a layer whose source was collected — "no runtime data" means nothing if Dynatrace was never asked.

## Node

```json
{"id": "k8s:pod:kind-lens/shop/checkout-7d9f", "kind": "Pod", "layer": "workload",
 "source": "k8s", "attrs": {"phase": "Running"}, "observed_at": "2026-12-19T09:00:00Z"}
```

| Field | Meaning |
|---|---|
| `id` | Stable ID, see below. Same object → same ID on every run. |
| `kind` | PascalCase type: `Pod`, `EC2Instance`, `LoadBalancer`… |
| `layer` | `infra`, `workload`, `runtime` or `delivery`. Fixed by source. |
| `source` | Which source produced it. Never `join`. |
| `attrs` | Free-form, non-sensitive properties. Per-kind attribute schemas come later. |
| `observed_at` | When this run saw it (UTC, RFC 3339). |

## ID scheme

`<source>:<kind>:<natural key>` — source and kind are lowercase; the natural key is whatever the source already uses to identify the object uniquely.

| Source | Layer | Kind (in ID) | Natural key | Example |
|---|---|---|---|---|
| `aws` | infra | `account` | account ID | `aws:account:123456789012` |
| | | `vpc` | VPC ID | `aws:vpc:vpc-0a1b2c3d` |
| | | `az` | AZ name | `aws:az:us-east-1a` |
| | | `subnet` | subnet ID | `aws:subnet:subnet-0aaa1111` |
| | | `ec2` | instance ID | `aws:ec2:i-0abc123` |
| | | `lb` | load balancer ARN | `aws:lb:arn:aws:elasticloadbalancing:…` |
| `k8s` | workload | `cluster` | cluster name | `k8s:cluster:kind-lens` |
| | | `node` | `cluster/node` | `k8s:node:kind-lens/ip-10-0-1-5` |
| | | `namespace` | `cluster/ns` | `k8s:namespace:kind-lens/shop` |
| | | `deployment`, `pod`, `service`, `ingress` | `cluster/ns/name` | `k8s:pod:kind-lens/shop/checkout-7d9f` |
| `dynatrace` | runtime | `service` | Dynatrace entity ID | `dynatrace:service:SERVICE-1A2B3C` |
| `gitlab` | delivery | `project`, `pipeline`, `commit`, `image` | project ID, pipeline ID, SHA, image digest | `gitlab:image:sha256:…` |

**Decision (approved):** Kubernetes keys are prefixed with the cluster name (`k8s:<kind>:<cluster>/...`) to prevent collisions across clusters in multi-cluster estates. See `docs/adr/ADR-002-k8s-cluster-prefixed-ids.md`.

AWS and Kubernetes keys are reconciled with Cartography's naming in `docs/CARTOGRAPHY_STUDY.md`, so IDs line up if we plug Cartography in later.

## Edge

```json
{"from": "k8s:node:kind-lens/ip-10-0-1-5", "to": "aws:ec2:i-0abc123", "type": "IS",
 "source": "join", "confidence": "exact", "attrs": {"key": "spec.providerID"}}
```

| Field | Meaning |
|---|---|
| `from`, `to` | Node IDs. Both must exist in the snapshot. |
| `type` | One of the edge types below. |
| `source` | The source that asserted it, or `join` for cross-layer edges. |
| `confidence` | `exact` (ID match, or asserted by the source itself) or `inferred` (name match). Drawn dashed when inferred. |
| `attrs` | Optional. For `CALLS`: latency, error rate, window. For joins: which key matched. |

An edge is identified by `(from, type, to)`; duplicates are invalid.

### Edge types

Direction reads as a sentence: *from* TYPE *to*.

| Type | Kind | Meaning | Example |
|---|---|---|---|
| `CONTAINS` | structural | Parent holds child within one source | account → VPC, VPC → subnet, AZ → subnet, subnet → EC2, cluster → namespace, namespace → deployment |
| `OWNS` | structural | Kubernetes controller ownership (ReplicaSets are collapsed) | Deployment → Pod |
| `SELECTS` | structural | Service label selector matches | Service → Pod |
| `RUNS_ON` | placement | Workload placed on compute | Pod → Node (from `spec.nodeName`) |
| `CALLS` | runtime | Observed call between services | `dynatrace:service` → `dynatrace:service` |
| `IS` | **join** | Same real thing seen by two sources | k8s Node → EC2; Deployment → Dynatrace service |
| `EXPOSED_BY` | **join** | Workload reachable through infra | Service/Ingress → load balancer |
| `BUILT_FROM` | **join** | Running image traced to delivery | Pod → GitLab image/pipeline/commit |

A **join edge** is any edge whose endpoints are in different layers; its `source` must be `join`. Edges within one layer carry the source that asserted them.

### Joins

Joins are plain code, never LLM guesses.

| Join | From → To | Key | Confidence |
|---|---|---|---|
| Pod runs on node | Pod → Node | `spec.nodeName` | exact (source `k8s`, same layer) |
| Node is EC2 | Node → EC2 | instance ID in `spec.providerID` | exact |
| Service behind LB | Service/Ingress → LB | LB hostname in `status.loadBalancer` | exact |
| Workload is runtime service | Deployment/Pod → Dynatrace service | cluster + namespace + workload name | inferred unless Dynatrace exposes the k8s UID |
| Image built by pipeline | Pod → GitLab image | image digest (exact) or tag (inferred) | as noted |

## Gaps

Anything that should have joined but matched nothing gets a gap marker, so the picture shows its own blind spots.

```json
{"node": "k8s:deployment:kind-lens/shop/cart", "missing_layer": "runtime",
 "reason": "no runtime data: not instrumented"}
```

Gaps live in their own top-level array rather than as nodes, so they never pollute views or diffs of real objects. A gap's `missing_layer` must belong to a source listed in `sources`.

## Sensitive data

Never in `attrs`: Secret contents, environment variable values, ConfigMap data, tokens, credentials. Names of Secrets and ConfigMaps may be referenced; values never.

## Checks beyond JSON Schema

JSON Schema validates each object's shape. These graph-wide rules are checked in code (`tests/`):

1. Node IDs are unique.
2. Every edge's `from` and `to` exist.
3. A node's ID prefix equals its `source`.
4. Edges between layers have `source: join`; edges within a layer do not.
5. No duplicate `(from, type, to)`.
6. Every gap points at an existing node and a layer whose source was collected.
