"""Tests for self-contained HTML rendering and the lens CLI."""

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

from lens.cli import main as cli_main
from lens.model import load_snapshot
from render.html import render_html

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "fixtures" / "raw"
TINY = ROOT / "fixtures" / "tiny.json"


def _assert_offline_html(html_text: str) -> None:
    assert "<script id=\"cytoscape-lib\">" in html_text
    assert "cytoscape" in html_text
    assert not re.search(r'<(?:script|link|img|iframe)[^>]+(?:src|href)\s*=\s*["\']https?://', html_text, re.I)
    assert not re.search(r'url\(\s*["\']?https?://', html_text, re.I)
    assert not re.search(r"\bfetch\s*\(", html_text)


def test_render_tiny_fixture_is_self_contained(tmp_path):
    snap = load_snapshot(TINY)
    html_text = render_html(snap, title="Tiny Test")
    _assert_offline_html(html_text)
    assert "Tiny Test" in html_text
    assert "aws:vpc:vpc-0a1b2c3d" in html_text

    # Syntax-check inline app script using node when available
    node_bin = shutil.which("node")
    if node_bin:
        match = re.search(r'<script id="lens-app">(.*?)</script>', html_text, re.S)
        assert match is not None
        js_file = tmp_path / "lens-app.js"
        js_file.write_text(match.group(1), encoding="utf-8")
        proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr


def test_render_escapes_script_closing_tag():
    snap = copy.deepcopy(load_snapshot(TINY))
    snap["nodes"][0]["attrs"]["note"] = "</script><script>alert(1)</script>"
    html_text = render_html(snap)
    assert "</script><script>alert(1)</script>" not in html_text
    assert "<\\/script>" in html_text


def test_cli_end_to_end_offline_workflow(tmp_path, capsys):
    assert cli_main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "aws" in out and "kubectl" in out and "dtctl" in out and "glab" in out

    full_snap = tmp_path / "full.json"
    assert cli_main([
        "collect",
        "--sources", "aws,k8s,dynatrace,gitlab",
        "--from-dir", str(RAW_DIR),
        "--out", str(full_snap),
    ]) == 0
    assert full_snap.is_file()

    assert cli_main(["validate", str(full_snap)]) == 0

    rejoined = tmp_path / "rejoined.json"
    assert cli_main(["join", str(full_snap), "--out", str(rejoined)]) == 0
    assert rejoined.is_file()

    out_html = tmp_path / "view.html"
    assert cli_main(["render", str(full_snap), "--view", "all", "--out", str(out_html)]) == 0
    assert out_html.is_file()
    _assert_offline_html(out_html.read_text(encoding="utf-8"))

    capsys.readouterr()
    assert cli_main(["diff", str(TINY), str(full_snap), "--json"]) == 0
    diff_out = json.loads(capsys.readouterr().out)
    assert "added_nodes" in diff_out
