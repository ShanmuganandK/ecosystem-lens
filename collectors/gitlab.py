"""GitLab read-only glab CLI collector.

Guardrail: uses read_api endpoints only. NEVER reads CI/CD variables or project tokens.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from lens.model import make_edge, make_node, make_snapshot, utc_now

from .base import CollectorError, load_raw_json, run_cli


def _glab_api(endpoint: str, hostname: str | None = None) -> Any:
    cmd = ["glab", "api", endpoint]
    if hostname:
        cmd.extend(["--hostname", hostname])
    return run_cli(cmd)


def get(projects: list[str] | None = None, hostname: str | None = None) -> dict[str, Any]:
    """Fetch raw GitLab projects, pipelines, commits, and container registry tags."""
    if projects:
        project_list = [_glab_api(f"projects/{quote(p, safe='')}", hostname=hostname) for p in projects]
    else:
        project_list = _glab_api("projects?membership=true&per_page=20", hostname=hostname)

    entries: list[dict[str, Any]] = []
    for proj in project_list if isinstance(project_list, list) else []:
        pid = proj.get("id")
        if pid is None:
            continue
        pipelines = _glab_api(f"projects/{pid}/pipelines?per_page=10", hostname=hostname)
        commits = _glab_api(f"projects/{pid}/repository/commits?per_page=10", hostname=hostname)
        images: list[dict[str, Any]] = []
        try:
            repos = _glab_api(f"projects/{pid}/registry/repositories?tags=true", hostname=hostname)
            for repo in repos if isinstance(repos, list) else []:
                rid = repo.get("id")
                repo_location = repo.get("location")
                for tag in repo.get("tags") or []:
                    tag_name = tag.get("name")
                    if rid is None or not tag_name:
                        continue
                    try:
                        detail = _glab_api(
                            f"projects/{pid}/registry/repositories/{rid}/tags/{quote(str(tag_name), safe='')}",
                            hostname=hostname,
                        )
                        if isinstance(detail, dict):
                            detail.setdefault("repository", repo_location)
                            images.append(detail)
                    except CollectorError:
                        images.append({"name": tag_name, "location": tag.get("location"), "repository": repo_location})
        except CollectorError:
            images = []

        entries.append(
            {
                "project": proj,
                "pipelines": pipelines if isinstance(pipelines, list) else [],
                "commits": commits if isinstance(commits, list) else [],
                "images": images,
            }
        )

    return {"hostname": hostname or "gitlab", "entries": entries}


def transform(
    raw: dict[str, Any],
    scope: str | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Transform raw glab api JSON payloads into an Ecosystem Lens snapshot."""
    ts = observed_at or utc_now()
    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add_node(node: dict[str, Any]) -> None:
        nodes_by_id[node["id"]] = node

    def add_edge(from_id: str, to_id: str, edge_type: str) -> None:
        if from_id in nodes_by_id and to_id in nodes_by_id:
            edges_by_key[(from_id, edge_type, to_id)] = make_edge(
                from_id, to_id, edge_type, source="gitlab", confidence="exact"
            )

    resolved_scope = scope or str(raw.get("hostname") or "gitlab")
    entries = raw.get("entries") or []

    for entry in entries:
        proj = entry.get("project") or {}
        pid = proj.get("id")
        if pid is None:
            continue
        proj_id = f"gitlab:project:{pid}"
        proj_attrs: dict[str, Any] = {}
        for src_k, dst_k in (
            ("path_with_namespace", "name"),
            ("default_branch", "default_branch"),
            ("web_url", "web_url"),
        ):
            if proj.get(src_k):
                proj_attrs[dst_k] = str(proj[src_k])
        add_node(make_node(proj_id, "Project", "gitlab", attrs=proj_attrs, observed_at=ts))

        pipeline_by_sha: dict[str, str] = {}
        pipeline_links: list[tuple[str, str]] = []
        for pipe in entry.get("pipelines") or []:
            pipe_num = pipe.get("id")
            if pipe_num is None:
                continue
            pipe_id = f"gitlab:pipeline:{pipe_num}"
            pipe_attrs: dict[str, Any] = {}
            for key in ("status", "ref", "sha", "web_url"):
                if pipe.get(key):
                    pipe_attrs[key] = str(pipe[key])
            add_node(make_node(pipe_id, "Pipeline", "gitlab", attrs=pipe_attrs, observed_at=ts))
            add_edge(proj_id, pipe_id, "CONTAINS")
            if pipe.get("sha"):
                sha = str(pipe["sha"])
                pipeline_by_sha[sha] = pipe_id
                pipeline_links.append((pipe_id, f"gitlab:commit:{sha}"))

        for commit in entry.get("commits") or []:
            sha = commit.get("id")
            if not sha:
                continue
            commit_id = f"gitlab:commit:{sha}"
            commit_attrs: dict[str, Any] = {}
            for src_k, dst_k in (
                ("short_id", "short_id"),
                ("title", "title"),
                ("author_name", "author"),
            ):
                if commit.get(src_k):
                    commit_attrs[dst_k] = str(commit[src_k])
            add_node(make_node(commit_id, "Commit", "gitlab", attrs=commit_attrs, observed_at=ts))
            add_edge(proj_id, commit_id, "CONTAINS")

        image_pipeline_links: list[tuple[str, str]] = []
        for img in entry.get("images") or []:
            digest = img.get("digest")
            location = img.get("location")
            tag_name = img.get("name") or img.get("tag")
            repo = img.get("repository")
            natural_key = str(digest or location or (f"{repo}:{tag_name}" if repo and tag_name else ""))
            if not natural_key:
                continue
            img_id = f"gitlab:image:{natural_key}"
            img_attrs: dict[str, Any] = {}
            if digest:
                img_attrs["digest"] = str(digest)
            if location:
                img_attrs["location"] = str(location)
            if repo:
                img_attrs["repository"] = str(repo)
            if tag_name:
                img_attrs["tag"] = str(tag_name)
            if location:
                img_attrs["name"] = str(location)
            elif repo and tag_name:
                img_attrs["name"] = f"{repo}:{tag_name}"
            add_node(make_node(img_id, "Image", "gitlab", attrs=img_attrs, observed_at=ts))
            add_edge(proj_id, img_id, "CONTAINS")

            if img.get("pipeline_id") is not None:
                image_pipeline_links.append((img_id, f"gitlab:pipeline:{img['pipeline_id']}"))
            elif img.get("revision") and str(img["revision"]) in pipeline_by_sha:
                image_pipeline_links.append((img_id, pipeline_by_sha[str(img["revision"])]))

        for pipe_id, commit_id in pipeline_links:
            add_edge(pipe_id, commit_id, "BUILT_FROM")
        for img_id, pipe_id in image_pipeline_links:
            add_edge(img_id, pipe_id, "BUILT_FROM")

    return make_snapshot(
        sources=[{"source": "gitlab", "collected_at": ts, "scope": resolved_scope}],
        nodes=sorted(nodes_by_id.values(), key=lambda n: n["id"]),
        edges=sorted(edges_by_key.values(), key=lambda e: (e["from"], e["type"], e["to"])),
        gaps=[],
        generated_at=ts,
    )


def collect(
    projects: list[str] | None = None,
    hostname: str | None = None,
    raw_dir: str | Path | None = None,
    observed_at: str | None = None,
) -> dict[str, Any]:
    """Collect a GitLab snapshot from live glab CLI or a recorded raw JSON directory."""
    raw = (
        load_raw_json(raw_dir, "gitlab.json")
        if raw_dir
        else get(projects=projects, hostname=hostname)
    )
    return transform(raw, scope=hostname, observed_at=observed_at)
