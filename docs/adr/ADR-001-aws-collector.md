# ADR-001: AWS collector uses read-only `aws` CLI with `get → transform` seam

- **Status:** Accepted
- **Date:** 2026-12-19

## Context

Ecosystem Lens needs an AWS infrastructure collector emitting `Account`, `VPC`, `AvailabilityZone`, `Subnet`, `EC2Instance`, and `LoadBalancer` nodes matching `schema/graph.schema.json`. We considered three options:

1. **Embed Cartography + Neo4j** and export AWS nodes from Neo4j.
2. **Use `boto3` directly** in `collectors/aws.py`.
3. **Shell out read-only to the `aws` CLI** (`--output json`) behind a strict `get() → transform()` boundary.

## Decision

Use **option 3: the `aws` CLI with `--output json`**, keeping `get()` (subprocess I/O) strictly separated from `transform()` (pure dict → snapshot mapping).

Commands invoked by `collectors/aws.py:get()` (all permitted under `ViewOnlyAccess`):

- `aws sts get-caller-identity --output json`
- `aws ec2 describe-vpcs --output json`
- `aws ec2 describe-subnets --output json`
- `aws ec2 describe-instances --output json`
- `aws elbv2 describe-load-balancers --output json`

Optional `--region` and `--profile` flags are forwarded verbatim when supplied.

## Consequences

- **Zero extra runtime dependencies:** `pyproject.toml` stays on `jsonschema` alone — no `boto3` / `botocore` install overhead where Python environments are locked down.
- **Reuses existing CLI auth:** SSO, assumed roles, corporate proxies, and MFA configured in `~/.aws` work automatically.
- **CLI auto-pagination:** `aws ec2 describe-*` and `aws elbv2 describe-*` auto-paginate by default in AWS CLI v2.
- **Offline testability:** `transform()` accepts saved CLI JSON payloads via `lens collect --from-dir fixtures/raw`, so development and CI need no AWS access or credentials.
- **Future escape hatch:** If latency or multi-region fan-out ever demands `boto3`, only `get()` needs a second backend; `transform()`, the snapshot schema, joins, and renderer remain untouched.
