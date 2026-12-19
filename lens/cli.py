"""Command-line interface for Ecosystem Lens."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from collectors import COLLECTORS, CollectorError
from render import write_html

from .diff import diff_snapshots, format_diff
from .join import join_snapshot
from .model import load_snapshot, merge_snapshots, save_snapshot
from .validate import validate_snapshot

_DOCTOR_TOOLS = (
    ("aws", ["aws", "--version"], "infra"),
    ("kubectl", ["kubectl", "version", "--client"], "workload"),
    ("dtctl", ["dtctl", "version"], "runtime"),
    ("glab", ["glab", "--version"], "delivery"),
)


def _default_snapshot_path() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    return Path("snapshots") / f"{stamp}.json"


def _parse_sources(raw: str) -> list[str]:
    names = [s.strip().lower() for s in raw.split(",") if s.strip()]
    if not names:
        raise ValueError("No sources specified. Choose from: aws, k8s, dynatrace, gitlab")
    unknown = [n for n in names if n not in COLLECTORS]
    if unknown:
        raise ValueError(f"Unknown source(s): {', '.join(unknown)}. Valid: {', '.join(COLLECTORS)}")
    return names


def _cmd_doctor(_args: argparse.Namespace) -> int:
    print(f"{'CLI':<10} {'LAYER':<10} {'STATUS':<12} DETAIL")
    print("-" * 72)
    for binary, version_cmd, layer in _DOCTOR_TOOLS:
        path = shutil.which(binary)
        if not path:
            print(f"{binary:<10} {layer:<10} {'missing':<12} not found on PATH (offline --from-dir still works)")
            continue
        try:
            proc = subprocess.run(version_cmd, capture_output=True, text=True, timeout=5, check=False)
            first_line = (proc.stdout or proc.stderr).strip().splitlines()[0] if (proc.stdout or proc.stderr).strip() else path
            status = "ready" if proc.returncode == 0 else "error"
            print(f"{binary:<10} {layer:<10} {status:<12} {first_line}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"{binary:<10} {layer:<10} {'error':<12} {exc}")
    return 0


def _cmd_collect(args: argparse.Namespace) -> int:
    try:
        source_names = _parse_sources(args.sources)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    raw_dir = Path(args.from_dir) if args.from_dir else None
    collected = []
    try:
        for name in source_names:
            if name == "aws":
                snap = COLLECTORS["aws"].collect(
                    region=args.aws_region,
                    profile=args.aws_profile,
                    raw_dir=raw_dir,
                )
            elif name == "k8s":
                snap = COLLECTORS["k8s"].collect(
                    context=args.k8s_context,
                    namespace=args.k8s_namespace,
                    raw_dir=raw_dir,
                )
            elif name == "dynatrace":
                snap = COLLECTORS["dynatrace"].collect(
                    context=args.dt_context,
                    timeframe=args.dt_timeframe,
                    raw_dir=raw_dir,
                )
            else:
                snap = COLLECTORS["gitlab"].collect(
                    projects=args.gitlab_project or None,
                    hostname=args.gitlab_host,
                    raw_dir=raw_dir,
                )
            collected.append(snap)
    except CollectorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    merged = merge_snapshots(collected)
    result = merged if args.no_join else join_snapshot(merged)
    out_path = Path(args.out) if args.out else _default_snapshot_path()
    try:
        save_snapshot(result, out_path, validate=True)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Wrote {out_path} ({len(result['nodes'])} nodes, "
        f"{len(result['edges'])} edges, {len(result['gaps'])} gaps)"
    )
    return 0


def _cmd_join(args: argparse.Namespace) -> int:
    snapshots = [load_snapshot(p) for p in args.snapshots]
    merged = merge_snapshots(snapshots)
    joined = join_snapshot(merged)
    out_path = Path(args.out)
    try:
        save_snapshot(joined, out_path, validate=True)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        f"Wrote {out_path} ({len(joined['nodes'])} nodes, "
        f"{len(joined['edges'])} edges, {len(joined['gaps'])} gaps)"
    )
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    snapshot = load_snapshot(args.snapshot)
    errors = validate_snapshot(snapshot)
    if errors:
        print(f"error: invalid snapshot {args.snapshot}:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    out_path = Path(args.out) if args.out else Path(args.snapshot).with_suffix(".html")
    try:
        write_html(
            snapshot,
            out_path,
            view=args.view,
            focus=args.focus,
            depth=args.depth,
            title=args.title,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {out_path}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    snapshot = load_snapshot(args.snapshot)
    errors = validate_snapshot(snapshot)
    if errors:
        print(f"INVALID ({len(errors)} error(s)):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(
        f"OK: {args.snapshot} ({len(snapshot['nodes'])} nodes, "
        f"{len(snapshot['edges'])} edges, {len(snapshot['gaps'])} gaps)"
    )
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    before = load_snapshot(args.before)
    after = load_snapshot(args.after)
    result = diff_snapshots(before, after)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(format_diff(result))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lens",
        description="Ecosystem Lens: one graph of AWS, Kubernetes, Dynatrace and GitLab.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser("doctor", help="Check installed read-only CLIs and versions.")
    p_doctor.set_defaults(func=_cmd_doctor)

    p_collect = sub.add_parser("collect", help="Collect snapshots from live CLIs or --from-dir.")
    p_collect.add_argument("--sources", default="aws,k8s,dynatrace,gitlab", help="Comma-separated sources.")
    p_collect.add_argument("--from-dir", help="Read recorded raw CLI JSON files instead of running live CLIs.")
    p_collect.add_argument("--out", help="Output snapshot JSON path (default: snapshots/<utc>.json).")
    p_collect.add_argument("--no-join", action="store_true", help="Skip cross-layer join step.")
    p_collect.add_argument("--aws-region", help="AWS region override.")
    p_collect.add_argument("--aws-profile", help="AWS CLI profile name.")
    p_collect.add_argument("--k8s-context", help="kubectl context / cluster name.")
    p_collect.add_argument("--k8s-namespace", help="Limit kubectl collection to one namespace.")
    p_collect.add_argument("--dt-context", help="dtctl context name.")
    p_collect.add_argument("--dt-timeframe", default="2h", help="Dynatrace lookback window label.")
    p_collect.add_argument("--gitlab-host", help="GitLab hostname for glab api.")
    p_collect.add_argument("--gitlab-project", action="append", help="GitLab project ID or path (repeatable).")
    p_collect.set_defaults(func=_cmd_collect)

    p_join = sub.add_parser("join", help="Merge and join one or more snapshot JSON files.")
    p_join.add_argument("snapshots", nargs="+", help="Input snapshot JSON file(s).")
    p_join.add_argument("--out", required=True, help="Output joined snapshot JSON path.")
    p_join.set_defaults(func=_cmd_join)

    p_render = sub.add_parser("render", help="Render a snapshot JSON file as self-contained HTML.")
    p_render.add_argument("snapshot", help="Input snapshot JSON file.")
    p_render.add_argument("--view", default="all", help="View filter: all or comma-separated layers.")
    p_render.add_argument("--focus", help="Focus node ID or substring match.")
    p_render.add_argument("--depth", type=int, default=2, help="Hop depth around --focus node (default: 2).")
    p_render.add_argument("--title", default="Ecosystem Lens", help="HTML document title.")
    p_render.add_argument("--out", help="Output HTML path (default: <snapshot>.html).")
    p_render.set_defaults(func=_cmd_render)

    p_validate = sub.add_parser("validate", help="Validate a snapshot JSON file against schema and graph rules.")
    p_validate.add_argument("snapshot", help="Input snapshot JSON file.")
    p_validate.set_defaults(func=_cmd_validate)

    p_diff = sub.add_parser("diff", help="Diff two snapshot JSON files by stable IDs.")
    p_diff.add_argument("before", help="Older snapshot JSON file.")
    p_diff.add_argument("after", help="Newer snapshot JSON file.")
    p_diff.add_argument("--json", action="store_true", help="Emit JSON diff output.")
    p_diff.set_defaults(func=_cmd_diff)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
