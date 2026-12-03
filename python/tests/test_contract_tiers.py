"""Verify declared test evidence and confinement with synthetic pytest cases."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from helpers import git
from repo_standard import test_tiers
from repo_standard.config import ConfigError, load_config
from repo_standard.test_tiers import (
    load_selections,
    run_contract_directory,
    run_tiers,
    selector_path,
)

HEADER = (
    'schema_version = "repo-standard-config/1"\nprofile = "python"\ncapabilities = ["windows"]\n'
)
CONTRACTS = '[test_tiers]\nroots = ["stage_contracts"]\n'


def selection(name: str, mode: str, selector: str, extra: str = "") -> str:
    return (
        f'[[test_tiers.selections]]\nname = "{name}"\nmode = "{mode}"\n'
        f'selectors = ["{selector}"]\n{extra}\n'
    )


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    (tmp_path / "stage_contracts").mkdir()
    (tmp_path / "stage_contracts/test_demo.py").write_text(
        'import os\n\ndef test_ready():\n    assert os.environ["SYNTHETIC_OFFLINE"] == "1"\n',
        encoding="utf-8",
    )
    return tmp_path


@pytest.fixture
def pytest_process(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    run = subprocess.run
    calls: list[list[str]] = []

    def run_locked(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
        calls.append(argv)
        assert argv[:3] == ["uv", "run", "--locked"]
        return run([sys.executable, *argv[argv.index("python") + 1 :]], **kwargs)

    monkeypatch.setattr(subprocess, "run", run_locked)
    return calls


def test_collection_required_execution_and_explicit_stage(
    tree: Path, pytest_process: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    selector = "stage_contracts/test_demo.py::test_ready"
    env = 'group = "native-fixture"\nenvironment = {SYNTHETIC_OFFLINE = "1"}'
    (tree / ".repo-standard.toml").write_text(
        HEADER
        + CONTRACTS
        + selection("index", "collect", "stage_contracts")
        + selection("ready", "required", selector, env)
        + selection("planned", "stage", selector, env),
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k never_matches")
    assert run_tiers(tree, "all") == 0
    collect, required = pytest_process
    assert collect[-3:] == ["--collect-only", "--", "stage_contracts"]
    assert required[3:5] == ["--group", "native-fixture"]
    assert required[-2:] == ["--", selector]
    with pytest.raises(ConfigError, match="declared stage"):
        run_tiers(tree, "stage", "ready")
    assert run_tiers(tree, "stage", "planned") == 0
    assert len(pytest_process) == 3


@pytest.mark.parametrize(
    ("body", "mode", "extra"),
    [
        ("# No cases here\n", "collect", ""),
        ("# No cases here\n", "required", ""),
        ("def test_ok():\n    pass\n", "required", 'producers = ["synthetic_missing_producer"]'),
        (
            "import pytest\n\n"
            "@pytest.mark.skip(reason='unavailable')\ndef test_skip():\n    pass\n",
            "required",
            "",
        ),
    ],
)
def test_missing_collection_producer_or_execution_fails(
    tree: Path, pytest_process: list[list[str]], body: str, mode: str, extra: str
) -> None:
    path = "stage_contracts/test_demo.py"
    (tree / path).write_text(body, encoding="utf-8")
    (tree / ".repo-standard.toml").write_text(
        HEADER + CONTRACTS + selection("strict", mode, path, extra), encoding="utf-8"
    )
    assert run_tiers(tree, "all") == 4
    assert len(pytest_process) == 1


@pytest.mark.parametrize(
    "path",
    [
        "--collect-only",
        "stage_contracts/../outside.py",
        "stage_contracts2/../x",
        "stage_contracts/a.py;echo",
        "stage_contracts/a.py::test_x -k other",
        r"stage_contracts\a.py",
        "C:/sample.py",
        "//host/share.py",
        "stage_contracts/AUX.py",
        "stage_contracts/test_demo.py::test_x::",
    ],
)
def test_selector_rejects_nonportable_paths_and_options(path: str) -> None:
    with pytest.raises(ConfigError):
        selector_path(path)


def test_rejects_undeclared_selector_and_root_prefix_escape(tree: Path) -> None:
    path = "stage_contracts-other/test_demo.py"
    (tree / "stage_contracts-other").mkdir()
    (tree / path).touch()
    cfg = tree / ".repo-standard.toml"
    cfg.write_text(HEADER + CONTRACTS + selection("outside", "stage", path), encoding="utf-8")
    with pytest.raises(ConfigError, match="outside the declared test roots"):
        load_selections(tree, load_config(tree))
    cfg.write_text(HEADER + CONTRACTS, encoding="utf-8")
    with pytest.raises(ConfigError, match="must appear in a required"):
        run_contract_directory(tree, "stage_contracts/test_demo.py")


def test_collect_directory_refuses_link_to_another_tree(tree: Path) -> None:
    outside = tree / "outside"
    outside.mkdir()
    try:
        (tree / "stage_contracts/link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links require Windows developer mode or privilege")
    (tree / ".repo-standard.toml").write_text(
        HEADER + CONTRACTS + selection("index", "collect", "stage_contracts"), encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="symbolic link"):
        load_selections(tree, load_config(tree))


@pytest.mark.parametrize(
    ("platform", "expected"),
    [("linux", "linux-case"), ("darwin", "linux-case"), ("win32", "windows-case")],
)
def test_required_selectors_match_platform(
    tree: Path, platform: str, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = "stage_contracts/test_demo.py"
    (tree / ".repo-standard.toml").write_text(
        HEADER
        + CONTRACTS
        + selection("linux-case", "required", path, 'platforms = ["linux"]')
        + selection("windows-case", "required", path, 'platforms = ["windows"]'),
        encoding="utf-8",
    )
    calls: list[str] = []

    def run(_root: Path, entry: test_tiers.Selection, _selector: str) -> int:
        calls.append(entry.name)
        return 0

    with monkeypatch.context() as context:
        context.setattr(sys, "platform", platform)
        context.setattr(test_tiers, "_run_selector", run)
        assert run_tiers(tree, "required") == 0
    assert calls == [expected]


def test_required_contract_evidence_covers_each_os_and_reports_the_head(
    tree: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = tree / ".repo-standard.toml"
    evidence = '[contract_evidence]\npublication = ["linux-case", "windows-case"]\n'
    path = "stage_contracts/test_demo.py"
    cases = selection("linux-case", "required", path, 'platforms = ["linux"]') + selection(
        "windows-case", "required", path, 'platforms = ["windows"]'
    )
    config.write_text(HEADER + CONTRACTS + cases + evidence, encoding="utf-8")
    git(tree, "init", "-q", "-b", "main")
    git(tree, "add", ".repo-standard.toml", path)
    git(tree, "commit", "-qm", "Synthetic contract evidence")
    commit = git(tree, "rev-parse", "HEAD").strip()
    monkeypatch.setattr(test_tiers, "_run_selector", lambda *_args: 0)
    assert run_tiers(tree, "required") == 0
    assert f"required contract Git head: {commit}" in capsys.readouterr().out
    config.write_text(
        (HEADER + CONTRACTS + cases + evidence).replace(
            '"linux-case", "windows-case"', '"linux-case"'
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="publication evidence must cover"):
        load_selections(tree, load_config(tree))
