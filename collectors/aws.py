"""AWS read-only CLI collector (see docs/adr/ADR-001-aws-collector.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lens.model import make_edge, make_node, make_snapshot, utc_now

from .base import load_raw_json, run_cli


def _aws_base_args(region: str | None = None, profile: str | None = None) -> list[str]:
    args = ["aws"]
    if profile:
        args.extend(["--profile", profile])
    if region:
        args.extend(["--region", region])
    return args


def _tag_name(tags: list[dict[str, Any]] | None) -> str | None:
    for tag in tags or []:
        if tag.get("Key") == "Name" and tag.get("Value"):
            return str(tag["Value"])
    return None


def get(region: str | None = None, profile: str | None = None) -> dict[str, Any]:
    """Fetch raw AWS inventory JSON using read-only aws CLI commands."""
    base = _aws_base_args(region=region, profile=profile)
    return {
        "region": region or "",
        "caller_identity": run_cli([*base, "sts", "get-caller-identity", "--output", "json"]),
        "vpcs": run_cli([*base, "ec2", "describe-vpcs", "--output", "json"]),
        "subnets": run_cli([*base, "ec2", "describe-subnets", "--output", "json"]),
        "instances": run_cli([*base, "ec2", "describe-instances", "--output", "json"]),
        "load_balancers": run_cli([*base, "elbv2", "describe-load-balancers", "--output", "json"]),
    }


def transform(
    raw: dict[str, Any],
    region: str | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Transform raw aws CLI JSON payloads into an Ecosystem Lens snapshot."""
    ts = observed_at or utc_now()
    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add_node(node: dict[str, Any]) -> None:
        nodes_by_id[node["id"]] = node

    def add_edge(from_id: str, to_id: str, edge_type: str = "CONTAINS") -> None:
        if from_id in nodes_by_id and to_id in nodes_by_id:
            edges_by_key[(from_id, edge_type, to_id)] = make_edge(
                from_id, to_id, edge_type, source="aws", confidence="exact"
            )

    resolved_region = region or raw.get("region") or ""
    if not resolved_region:
        for subnet in raw.get("subnets", {}).get("Subnets", []):
            az = subnet.get("AvailabilityZone")
            if az and len(az) > 1:
                resolved_region = az[:-1]
                break

    identity = raw.get("caller_identity", {})
    account_id = identity.get("Account")
    account_node_id: str | None = None
    if account_id:
        account_node_id = f"aws:account:{account_id}"
        attrs: dict[str, Any] = {}
        if identity.get("AccountAlias"):
            attrs["name"] = str(identity["AccountAlias"])
        add_node(make_node(account_node_id, "Account", "aws", attrs=attrs, observed_at=ts))

    # VPCs
    vpc_ids: list[tuple[str, str]] = []
    for vpc in raw.get("vpcs", {}).get("Vpcs", []):
        vid = vpc.get("VpcId")
        if not vid:
            continue
        nid = f"aws:vpc:{vid}"
        attrs = {}
        if vpc.get("CidrBlock"):
            attrs["cidr"] = vpc["CidrBlock"]
        if resolved_region:
            attrs["region"] = resolved_region
        name = _tag_name(vpc.get("Tags"))
        if name:
            attrs["name"] = name
        add_node(make_node(nid, "VPC", "aws", attrs=attrs, observed_at=ts))
        vpc_ids.append((nid, vid))

    # AvailabilityZones & Subnets
    subnet_links: list[tuple[str, str | None, str | None]] = []
    for subnet in raw.get("subnets", {}).get("Subnets", []):
        sid = subnet.get("SubnetId")
        if not sid:
            continue
        az = subnet.get("AvailabilityZone")
        az_node_id: str | None = None
        if az:
            az_node_id = f"aws:az:{az}"
            if az_node_id not in nodes_by_id:
                az_attrs = {"region": resolved_region or az[:-1]}
                add_node(make_node(az_node_id, "AvailabilityZone", "aws", attrs=az_attrs, observed_at=ts))
        nid = f"aws:subnet:{sid}"
        attrs = {}
        if subnet.get("CidrBlock"):
            attrs["cidr"] = subnet["CidrBlock"]
        if az:
            attrs["availability_zone"] = az
        name = _tag_name(subnet.get("Tags"))
        if name:
            attrs["name"] = name
        add_node(make_node(nid, "Subnet", "aws", attrs=attrs, observed_at=ts))
        vpc_node_id = f"aws:vpc:{subnet['VpcId']}" if subnet.get("VpcId") else None
        subnet_links.append((nid, vpc_node_id, az_node_id))

    # EC2 Instances
    instance_links: list[tuple[str, str]] = []
    for reservation in raw.get("instances", {}).get("Reservations", []):
        for inst in reservation.get("Instances", []):
            iid = inst.get("InstanceId")
            if not iid:
                continue
            nid = f"aws:ec2:{iid}"
            attrs = {}
            if inst.get("InstanceType"):
                attrs["instance_type"] = inst["InstanceType"]
            if inst.get("PrivateIpAddress"):
                attrs["private_ip"] = inst["PrivateIpAddress"]
            state = inst.get("State", {})
            if isinstance(state, dict) and state.get("Name"):
                attrs["state"] = state["Name"]
            name = _tag_name(inst.get("Tags"))
            if name:
                attrs["name"] = name
            add_node(make_node(nid, "EC2Instance", "aws", attrs=attrs, observed_at=ts))
            subnet_id = inst.get("SubnetId")
            if subnet_id:
                instance_links.append((f"aws:subnet:{subnet_id}", nid))

    # Load Balancers (ELBv2)
    lb_links: list[tuple[str, str]] = []
    for lb in raw.get("load_balancers", {}).get("LoadBalancers", []):
        arn = lb.get("LoadBalancerArn")
        if not arn:
            continue
        nid = f"aws:lb:{arn}"
        attrs = {}
        if lb.get("Type"):
            attrs["type"] = lb["Type"]
        if lb.get("DNSName"):
            attrs["dns_name"] = lb["DNSName"]
        if lb.get("Scheme"):
            attrs["scheme"] = lb["Scheme"]
        if lb.get("LoadBalancerName"):
            attrs["name"] = lb["LoadBalancerName"]
        add_node(make_node(nid, "LoadBalancer", "aws", attrs=attrs, observed_at=ts))
        vpc_id = lb.get("VpcId")
        if vpc_id:
            lb_links.append((f"aws:vpc:{vpc_id}", nid))

    # Structural edges
    for vpc_node_id, _ in vpc_ids:
        if account_node_id:
            add_edge(account_node_id, vpc_node_id)
    for subnet_node_id, vpc_node_id, az_node_id in subnet_links:
        if vpc_node_id:
            add_edge(vpc_node_id, subnet_node_id)
        if az_node_id:
            add_edge(az_node_id, subnet_node_id)
    for subnet_node_id, inst_node_id in instance_links:
        add_edge(subnet_node_id, inst_node_id)
    for vpc_node_id, lb_node_id in lb_links:
        add_edge(vpc_node_id, lb_node_id)

    scope_parts = [p for p in (str(account_id) if account_id else "", resolved_region) if p]
    scope = "/".join(scope_parts) or "aws"
    return make_snapshot(
        sources=[{"source": "aws", "collected_at": ts, "scope": scope}],
        nodes=sorted(nodes_by_id.values(), key=lambda n: n["id"]),
        edges=sorted(edges_by_key.values(), key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=[],
        generated_at=ts,
    )


def collect(
    region: str | None = None,
    profile: str | None = None,
    raw_dir: str | Path | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Collect an AWS snapshot from live aws CLI or a recorded raw JSON directory."""
    raw = load_raw_json(raw_dir, "aws.json") if raw_dir else get(region=region, profile=profile)
    return transform(raw, region=region, observed_at=observed_at)
