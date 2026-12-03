"""Use real pinned diagnostics to exercise the Git-backed Python ratchet."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT, git
from repo_standard import python_quality
from repo_standard.check import CheckOptions, run_check
from repo_standard.config import ConfigError, load_config
from repo_standard.ratchet import compare_baseline

BASELINE = ".standard/baseline.json"
CONFIG = ".repo-standard.toml"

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
    shutil.copyfile(ROOT / "template" / BASELINE, tmp_path / BASELINE)
    (tmp_path / CONFIG).write_text(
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


def _enable(repo: Path, enabled: bool) -> None:
    config = repo / CONFIG
    before = str(not enabled).lower()
    after = str(enabled).lower()
    config.write_text(
        config.read_text().replace(f"python_ratchet = {before}", f"python_ratchet = {after}")
    )


def _record(repo: Path, findings: list[dict[str, str]]) -> None:
    (repo / BASELINE).write_text(json.dumps({"findings": findings}))


def _fingerprints(
    repo: Path, capsys: pytest.CaptureFixture[str], tool: str
) -> list[dict[str, str]]:
    assert python_quality.run_python_check(repo, tool, ["fingerprints"]) == 4
    return [json.loads(line) for line in capsys.readouterr().out.splitlines()]


@pytest.fixture
def activation(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> tuple[Path, list[dict[str, str]]]:
    _enable(repo, False)
    git(repo, "commit", "-qam", "Adopt with the default empty baseline")
    git(repo, "checkout", "-qb", "candidate")
    _enable(repo, True)
    findings = _fingerprints(repo, capsys, "ruff") + _fingerprints(repo, capsys, "mypy")
    _record(repo, findings)
    git(repo, "commit", "-qam", "Initialize the Python ratchet")
    monkeypatch.setenv("REPO_STANDARD_BASE", "main")
    return repo, findings


def test_initialization_passes_for_both_pinned_tools(
    activation: tuple[Path, list[dict[str, str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _ = activation
    report = run_check(repo, CheckOptions(merge_base="main", with_drift=False))
    ratchet = [f for f in report.findings if f.rule.startswith("STD-020.baseline-")]
    assert [(f.rule, f.level) for f in ratchet] == [("STD-020.baseline-init", "info")]
    for tool in ("ruff", "mypy"):
        assert python_quality.run_python_check(repo, tool, []) == 0
        assert f"PR performs {tool} baseline initialization (1 findings)" in capsys.readouterr().out


@pytest.mark.parametrize("change", ["extra", "missing", "duplicate", "other-rule"])
def test_initialization_rejects_an_inexact_baseline(
    activation: tuple[Path, list[dict[str, str]]], capsys: pytest.CaptureFixture[str], change: str
) -> None:
    repo, findings = activation
    if change == "missing":
        findings.pop(0)
    elif change == "duplicate":
        findings.append(findings[0])
    else:
        rule = "STD-020.ruff" if change == "extra" else "STD-001.drift"
        findings.append({"rule": rule, "fingerprint": "abcdef0123456789"})
    _record(repo, findings)
    git(repo, "commit", "-qam", "Change initial entries")
    assert python_quality.run_python_check(repo, "ruff", []) == 4
    rule = "mismatch" if change in ("extra", "missing") else "invalid"
    assert f"STD-020.baseline-init-{rule}" in capsys.readouterr().out


def test_expansion_after_initialization_fails(
    activation: tuple[Path, list[dict[str, str]]],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, findings = activation
    git(repo, "branch", "initialized")
    new_function = DEBT[DEBT.index("def ") :].replace("existing", "new")
    (repo / "src/demo.py").write_text(f"{DEBT}\n\n{new_function}")
    findings = [*_fingerprints(repo, capsys, "ruff"), findings[1]]
    _record(repo, findings)
    git(repo, "commit", "-qam", "Try to baseline new debt")
    monkeypatch.setenv("REPO_STANDARD_BASE", "initialized")
    assert python_quality.run_python_check(repo, "ruff", []) == 4
    assert "STD-020.baseline-expanded" in capsys.readouterr().out


def test_initialization_rejects_reduced_settings(
    activation: tuple[Path, list[dict[str, str]]], capsys: pytest.CaptureFixture[str]
) -> None:
    repo, _ = activation
    config = repo / "pyproject.toml"
    config.write_text(
        config.read_text() + '\n[tool.ruff.lint.per-file-ignores]\n"src/*.py" = ["F841"]\n'
    )
    _record(repo, _fingerprints(repo, capsys, "mypy"))
    git(repo, "commit", "-qam", "Reduce Ruff diagnostics")
    assert python_quality.run_python_check(repo, "ruff", []) == 4
    assert "baseline initialization must preserve Ruff and mypy settings" in capsys.readouterr().out


def test_initialization_rejects_tool_version_drift(
    activation: tuple[Path, list[dict[str, str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = activation

    def wrong_version(_root: Path, argv: list[str]) -> subprocess.CompletedProcess[str]:
        assert argv == ["ruff", "--version"]
        return subprocess.CompletedProcess(argv, 0, stdout="ruff 0.0.1\n")

    monkeypatch.setattr(python_quality, "_tool", wrong_version)
    with pytest.raises(ConfigError, match="runtime differs from its pinned version"):
        python_quality.run_python_check(repo, "ruff", [])


def test_initialization_cannot_be_rearmed_or_use_a_stale_base(
    activation: tuple[Path, list[dict[str, str]]],
) -> None:
    repo, _ = activation
    git(repo, "branch", "stale", "main")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "--ff-only", "candidate")
    _enable(repo, False)
    _record(repo, [])
    assert (
        "must stay enabled"
        in compare_baseline(repo, BASELINE, "main", cfg=load_config(repo)).findings[0].message
    )
    git(repo, "restore", CONFIG, BASELINE)
    git(repo, "checkout", "-q", "stale")
    git(repo, "cherry-pick", "candidate")
    # Give the competing branch a distinct head with the original merge base.
    git(repo, "commit", "--amend", "-qm", "Another proposed initialization")
    assert (
        "requires an up-to-date PR branch"
        in compare_baseline(repo, BASELINE, "main", cfg=load_config(repo)).findings[0].message
    )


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


def test_already_enforced_empty_baseline_refuses_initialization(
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
