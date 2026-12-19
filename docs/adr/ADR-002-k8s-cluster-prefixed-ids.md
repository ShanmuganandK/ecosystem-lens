# ADR-002: Prefix Kubernetes node IDs with the cluster name

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

The initial draft plan proposed Kubernetes node IDs shaped like `k8s:pod:<namespace>/<name>` (for example, `k8s:pod:prod/checkout-7d9f`). In real estates with multiple clusters, namespaces like `prod`, `shop`, or `default` and identically named Deployments/Services/Nodes appear in more than one cluster, causing ID collisions when merging snapshots.

## Decision

All Kubernetes resource IDs except `Cluster` itself are prefixed with `<cluster>/`:

- `k8s:cluster:<cluster>`
- `k8s:node:<cluster>/<node>`
- `k8s:namespace:<cluster>/<namespace>`
- `k8s:deployment:<cluster>/<namespace>/<name>`
- `k8s:pod:<cluster>/<namespace>/<name>`
- `k8s:service:<cluster>/<namespace>/<name>`
- `k8s:ingress:<cluster>/<namespace>/<name>`

This matches the approved pattern in `docs/DATA_MODEL.md` and `fixtures/tiny.json`.

## Consequences

- Merging snapshots from multiple EKS/Kubernetes clusters into one graph never collides on shared namespace or workload names.
- Cross-layer joins (such as Dynatrace `k8s.cluster.name` + `k8s.namespace.name` + `k8s.workload.name`) can distinguish identical workloads across clusters.
- The collector records the resolved cluster name (from `--k8s-context` or `kubectl config current-context`) consistently in both `sources[].scope` and every emitted node ID.
