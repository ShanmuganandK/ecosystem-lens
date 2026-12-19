"""Shared subprocess and offline fixture helpers for read-only CLI collectors."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


class CollectorError(RuntimeError):
    """Raised when a collector CLI is unavailable, fails, or returns invalid JSON."""


def run_cli(
    cmd: list[str],
    timeout: int = 60,
    expect_json: bool = True,
) -> Any:
    """Run a read-only CLI command and return parsed JSON (or stripped stdout)."""
    if not cmd:
        raise CollectorError("Empty CLI command")
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise CollectorError(f"CLI binary not found: {cmd[0]!r}. Run 'lens doctor' to check installed CLIs.") from exc
    except subprocess.TimeoutExpired as exc:
        raise CollectorError(f"Command timed out after {timeout}s: {' '.join(cmd)}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise CollectorError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{detail}")

    output = proc.stdout.strip()
    if not expect_json:
        return output
    if not output:
        raise CollectorError(f"Command returned empty JSON output: {' '.join(cmd)}")
    try:
        return json.loads(output)
    except json.JSONDecodeError as exc:
        raise CollectorError(f"Command returned invalid JSON: {' '.join(cmd)}: {exc}") from exc


def load_raw_json(from_dir: str | Path, filename: str) -> Any:
    """Load a recorded raw CLI JSON fixture from a directory."""
    path = Path(from_dir) / filename
    if not path.is_file():
        raise CollectorError(f"Raw fixture file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))
