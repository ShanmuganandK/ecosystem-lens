# Cartography Study (Brick 1)

Notes from studying [CNCF Cartography](https://github.com/cartography-cncf/cartography) to keep Ecosystem Lens simple, deterministic, and compatible with Cartography's naming where it helps.

## Sync loop vs. immutable snapshots

Cartography uses a four-stage sync loop per intel module against a long-lived Neo4j store:

1. **get** — query the cloud or orchestrator API (e.g. AWS boto3, Kubernetes client).
2. **transform** — shape raw API payloads into typed node/edge dictionaries.
3. **load** — merge nodes and edges into Neo4j stamped with `lastupdated = update_tag` (an integer run epoch).
4. **cleanup** — delete any node or relationship from that source whose `lastupdated != update_tag`.

Ecosystem Lens borrows **get → transform → load → cleanup**, with one intentional simplification:

| Concern | Cartography (Neo4j) | Ecosystem Lens (v0.1 snapshots) |
|---|---|---|
| Storage | Long-lived Neo4j graph DB | Immutable per-run JSON files in `snapshots/` |
| Freshness stamp | Integer `update_tag` (`lastupdated`) | UTC RFC 3339 `observed_at` per node, `collected_at` per source run |
| Cleanup / drift | Explicit Cypher deletion of stale `update_tag` rows | Implicit: objects absent from a run are simply not emitted in the new snapshot |
| Cross-run diff | Requires history/snapshots outside Neo4j | Native: `lens diff before.json after.json` compares stable IDs |
| Runtime footprint | Python + Neo4j server | Python stdlib + `jsonschema` + read-only CLIs |

**Decision:** We do **not** need an `update_tag` field or Neo4j in v0.1. Each collector writes a fresh snapshot stamped with `observed_at`, and `merge_snapshots()` keeps the latest `observed_at` when merging overlapping runs. If we ever add a long-lived store later, `observed_at` (or the snapshot's `collected_at`) serves directly as the `update_tag` equivalent.

## ID & relationship reconciliation

Cartography uses native cloud/cluster identifiers inside Neo4j node labels. Ecosystem Lens wraps those exact same natural keys in `<source>:<kind>:<natural key>` so future interoperability requires only a mechanical prefix strip/add:

| Ecosystem Lens ID | Ecosystem Lens `kind` | Cartography label | Cartography key | Match |
|---|---|---|---|---|
| `aws:account:<account_id>` | `Account` | `AWSAccount` | `id` (12-digit account ID) | Exact |
| `aws:vpc:<vpc_id>` | `VPC` | `AWSVpc` | `id` (`VpcId`) | Exact |
| `aws:az:<az_name>` | `AvailabilityZone` | *(property on subnet)* | `availability_zone` | Promoted to node for multi-AZ visuals |
| `aws:subnet:<subnet_id>` | `Subnet` | `EC2Subnet` | `subnetid` (`SubnetId`) | Exact |
| `aws:ec2:<instance_id>` | `EC2Instance` | `EC2Instance` | `id` (`InstanceId`) | Exact |
| `aws:lb:<lb_arn>` | `LoadBalancer` | `LoadBalancerV2` | `id` (`LoadBalancerArn`) | Exact |
| `k8s:cluster:<cluster>` | `Cluster` | `KubernetesCluster` | `id` / `name` | Exact |
| `k8s:node:<cluster>/<node>` | `Node` | `KubernetesNode` | cluster + node name | Cluster-prefixed (ADR-002) |
| `k8s:namespace:<cluster>/<ns>` | `Namespace` | `KubernetesNamespace` | cluster + namespace | Cluster-prefixed (ADR-002) |
| `k8s:deployment:<cluster>/<ns>/<name>` | `Deployment` | `KubernetesDeployment` | cluster + ns + name | Cluster-prefixed (ADR-002) |
| `k8s:pod:<cluster>/<ns>/<name>` | `Pod` | `KubernetesPod` | cluster + ns + name | Cluster-prefixed (ADR-002) |
| `k8s:service:<cluster>/<ns>/<name>` | `Service` | `KubernetesService` | cluster + ns + name | Cluster-prefixed (ADR-002) |
| `k8s:ingress:<cluster>/<ns>/<name>` | `Ingress` | `KubernetesIngress` | cluster + ns + name | Cluster-prefixed (ADR-002) |

### Edge mapping highlights

- `Account → VPC`, `VPC → Subnet`, `AZ → Subnet`, `Subnet → EC2Instance`, `VPC → LoadBalancer` all normalize to `CONTAINS` (`source: "aws"`).
- `Deployment → Pod` collapses intermediate ReplicaSets into `OWNS` (`source: "k8s"`).
- `Service → Pod` and `Ingress → Service` use `SELECTS` (`source: "k8s"`).
- `Pod → Node` uses `RUNS_ON` (`source: "k8s"`, `spec.nodeName`).
- Cross-layer links (`Node IS EC2Instance`, `Service/Ingress EXPOSED_BY LoadBalancer`, `Deployment IS Dynatrace Service`, `Pod/Deployment BUILT_FROM GitLab Image`) always carry `source: "join"`.

## Why not depend on Cartography directly?

1. **No Neo4j requirement:** Users running Ecosystem Lens in restricted environments need a portable single-file workflow (`collect → JSON → HTML`), not a database server.
2. **CLI-first read-only posture:** Corporate workstations often grant pre-authenticated read-only CLI sessions (`aws`, `kubectl`, `dtctl`, `glab`) without wanting extra SDK setups or persistent credentials.
3. **Clean exit ramp:** Because our natural keys match Cartography's identifiers, a future `collectors/cartography_export.py` or Neo4j loader can be added without breaking the snapshot schema or renderer.
