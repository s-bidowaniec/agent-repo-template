"""Use real pinned diagnostics to exercise the Git-backed Python ratchet."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT, git
from repo_standard import python_quality
from repo_standard.config import ConfigError

DEBT = '''"""Synthetic application module."""


def existing() -> int:
    """Return a fixture value."""
    unused = 1
    return "wrong"
'''


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/demo.py").write_text(DEBT, encoding="utf-8")
    (tmp_path / ".standard").mkdir()
    shutil.copyfile(ROOT / "template/.standard/ruff.toml", tmp_path / ".standard/ruff.toml")
    (tmp_path / ".repo-standard.toml").write_text(
        'schema_version = "repo-standard-config/1"\nprofile = "python"\npython_layout = "src"\n'
        "[checks]\npython_ratchet = true\n",
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff]\nextend = ".standard/ruff.toml"\n'
        '[tool.mypy]\nstrict = true\nfiles = ["src"]\n',
        encoding="utf-8",
    )
    (tmp_path / ".copier-answers.yml").write_text("{}\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main")
    git(
        tmp_path,
        "add",
        "src",
        ".standard",
        ".repo-standard.toml",
        ".copier-answers.yml",
        "pyproject.toml",
    )
    git(tmp_path, "commit", "-qm", "Legacy fixture")
    monkeypatch.delenv("REPO_STANDARD_BASE", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)

    def run(root: Path, argv: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", *argv], cwd=root, capture_output=True, text=True, check=False
        )

    monkeypatch.setattr(python_quality, "_tool", run)
    return tmp_path


@pytest.mark.parametrize(("tool", "code"), [("ruff", "F841"), ("mypy", "return-value")])
def test_fingerprints_grandfather_only_unchanged_scopes(
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tool: str,
    code: str,
) -> None:
    run = python_quality.run_python_check
    assert run(repo, tool, ["fingerprints"]) == 4
    found = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert len(found) == 1
    assert code in found[0]["message"]
    baseline = repo / ".standard/baseline.json"
    baseline.write_text(json.dumps({"findings": found}), encoding="utf-8")
    git(repo, "add", ".standard/baseline.json")
    git(repo, "commit", "-qm", "Record one legacy diagnostic")
    git(repo, "checkout", "-qb", "candidate")
    monkeypatch.setenv("REPO_STANDARD_BASE", "main")
    assert run(repo, tool, []) == 0
    src = repo / "src/demo.py"
    src.write_text(
        DEBT + '\n\ndef added() -> int:\n    """Return a clean result."""\n    return 1\n'
    )
    assert run(repo, tool, []) == 0
    src.write_text(src.read_text().replace("unused = 1", "unused = 1\n    pass"), encoding="utf-8")
    assert run(repo, tool, []) == 4
    assert code in capsys.readouterr().out


def test_protected_merge_base_refuses_new_baseline_entries(
    repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run = python_quality.run_python_check
    assert run(repo, "ruff", ["fingerprints"]) == 4
    findings = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    git(repo, "checkout", "-qb", "candidate")
    (repo / ".standard/baseline.json").write_text(json.dumps({"findings": findings}))
    git(repo, "add", ".standard/baseline.json")
    git(repo, "commit", "-qm", "Attempt to self-approve debt")
    monkeypatch.setenv("REPO_STANDARD_BASE", "main")
    assert run(repo, "ruff", []) == 4
    assert "STD-020.baseline-expanded" in capsys.readouterr().out


def test_ratchet_rejects_reduced_effective_scope_and_tool_errors(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = repo / "pyproject.toml"
    original = config.read_text()
    config.write_text(original + '\n[tool.ruff.lint]\nselect = ["F"]\n')
    with pytest.raises(ConfigError, match="remove required rules"):
        python_quality.run_python_check(repo, "ruff", [])
    (repo / "other.py").write_text('"""Synthetic file outside the configured source scope."""\n')
    config.write_text(original.replace('files = ["src"]', 'files = ["other.py"]'))
    with pytest.raises(ConfigError, match="mypy omits"):
        python_quality.run_python_check(repo, "mypy", [])

    def unavailable(*_args: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("missing tool")

    monkeypatch.setattr(python_quality, "_tool", unavailable)
    for tool in ("ruff", "mypy"):
        with pytest.raises(ConfigError, match="could not complete"):
            python_quality.run_python_check(repo, tool, [])
