"""Read-only CLI collectors for AWS, Kubernetes, Dynatrace, and GitLab."""

from . import aws, dynatrace, gitlab, k8s
from .base import CollectorError, load_raw_json, run_cli

COLLECTORS = {
    "aws": aws,
    "k8s": k8s,
    "dynatrace": dynatrace,
    "gitlab": gitlab,
}

__all__ = [
    "COLLECTORS",
    "CollectorError",
    "aws",
    "dynatrace",
    "gitlab",
    "k8s",
    "load_raw_json",
    "run_cli",
]
