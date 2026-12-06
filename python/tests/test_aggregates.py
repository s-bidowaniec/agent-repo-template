from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from copier import run_copy, run_update

from helpers import ROOT, SHA, git, make_template
from repo_standard.cli import main
from repo_standard.config import load_config
from repo_standard.docs import check_links


def test_generated_views_are_reproducible_and_kept_out_of_git(
    renderer: Callable[..., Path],
) -> None:
    root = renderer(profile="mixed", capabilities='["mcp"]', mcp_prefix="demo")
    claim = root / "docs/claims/42.md"
    claim.write_text(
        "---\nowner: Session A\nstatus: in-review\nbranch: feat/42-work\nsince: 2026-01-15\n---\n",
        encoding="utf-8",
    )
    guide = root / "docs/usage.md"
    guide.write_text(
        "---\ntitle: Usage\nsummary: Run the tool\nsection: Guides\n---\n\n# Usage\n",
        encoding="utf-8",
    )
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    cfg = load_config(root)
    assert check_links(root, cfg) == []
    assert not (root / "llms.txt").exists()
    assert main(["generate-docs", "--root", str(root)]) == 0
    assert "- [Usage](docs/usage.md): Run the tool" in (root / "llms.txt").read_text()
    assert "- [Usage](usage.md): Run the tool" in (root / "docs/index.md").read_text()
    assert (
        "| [#42](claims/42.md) | Session A | in-review |" in (root / "docs/claims.md").read_text()
    )
    assert (root / "docs/tools.md").read_text().count("| `ping` | `demo_ping` |") == 2
    assert check_links(root, cfg) == []
    assert not git(root, "ls-files", "llms.txt", "docs/index.md", "docs/claims.md", "docs/tools.md")
    guide.write_text(guide.read_text().replace("Usage", "Instructions"), encoding="utf-8")
    assert {(f.rule, f.path) for f in check_links(root, cfg)} == {
        ("STD-010.aggregate-drift", "llms.txt"),
        ("STD-010.aggregate-drift", "docs/index.md"),
    }
    assert main(["generate-docs", "--root", str(root)]) == 0
    git(root, "add", "-f", "docs/index.md")
    assert [f.rule for f in check_links(root, cfg)] == ["STD-010.aggregate-tracked"]
    claim.write_text(claim.read_text().replace("in-review", "invalid"), encoding="utf-8")
    assert [f.rule for f in check_links(root, cfg)] == ["STD-010.aggregate-input"]


@pytest.mark.parametrize("layout", ["python/src", "src"])
def test_python_registry_discovers_a_new_tool_without_registry_edits(
    renderer: Callable[..., Path], layout: str
) -> None:
    root = renderer(python_layout=layout)
    tools = root / layout / "demo_tool/tools"
    (tools / "echo_message.py").write_text(
        '"""Return the message."""\n\ndef run(value: str) -> str:\n    return value\n',
        encoding="utf-8",
    )
    tests = root / ("tests/unit" if layout == "src" else "python/tests")
    (tests / "test_tool_echo_message.py").write_text(
        "from demo_tool.tools.echo_message import run\n\n"
        "def test_echo() -> None:\n    assert run('hi') == 'hi'\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(tests)],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / layout)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_update_preserves_legacy_seeds(tmp_path: Path) -> None:
    old_tag, new_tag = "v1.0.0rc18", "v1.0.0rc19"
    candidate = make_template(tmp_path / "source", old_tag, candidate_tag=new_tag)
    project = tmp_path / "project"
    run_copy(
        str(candidate),
        project,
        vcs_ref=old_tag,
        data={"project_slug": "demo-tool", "description": "A test tool", "standard_sha": SHA},
        defaults=True,
        quiet=True,
    )
    preserved = {
        path: (project / path).read_bytes()
        for path in ("llms.txt", "docs/index.md", "docs/claims.md", "docs/adr/README.md")
    }
    git(project, "init", "-q", "-b", "main")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "Legacy render")
    run_update(
        project,
        vcs_ref=new_tag,
        defaults=True,
        overwrite=True,
        quiet=True,
        data={"standard_sha": git(candidate, "rev-parse", new_tag).strip()},
    )
    assert not load_config(project).generated_aggregates
    for path, body in preserved.items():
        assert (project / path).read_bytes() == body
    git(project, "add", "-A")
    assert check_links(project, load_config(project)) == []
    assert (ROOT / "standard/migrations/per-change-files.md").is_file()
