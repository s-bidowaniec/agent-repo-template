"""Collect and run declared pytest selections with separate evidence for each tier."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from repo_standard.config import ConfigError, RepoConfig, load_config
from repo_standard.findings import Finding
from repo_standard.paths import confined_path, is_link, portable_parts

LABEL = re.compile(r"[a-z][a-z0-9-]*", re.ASCII)
MODULE = re.compile(r"[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*", re.ASCII)
NODE = re.compile(r"[a-zA-Z_]\w*(?:\[[a-zA-Z0-9_.-]+\])?", re.ASCII)
ENV_KEY = re.compile(r"[A-Z_][A-Z_0-9]*", re.ASCII)
RESERVED_ENV_PREFIXES = ("PYTEST_", "PYTHON", "UV_", "GITHUB_", "FORGEJO_", "RUNNER_")
RESERVED_ENV_KEYS = {
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "VIRTUAL_ENV",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
}
MODES = {"collect", "required", "stage"}
PLATFORMS = {"linux", "windows"}
BASE_CONTRACT = "tests/contract"
EVIDENCE_TYPES = {"cli", "paths", "publication", "worker"}
TEST_PROCESS = """
import importlib
import json
import sys

import pytest

for name in json.loads(sys.argv[1]):
    importlib.import_module(name)
sys.exit(pytest.main(sys.argv[2:]))
"""


@dataclass(frozen=True)
class Selection:
    """One named selection and the runtime it needs."""

    name: str
    mode: str
    selectors: tuple[str, ...]
    platforms: tuple[str, ...] = ()
    group: str | None = None
    producers: tuple[str, ...] = ()
    environment: tuple[tuple[str, str], ...] = ()


def _strings(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigError(f"{field} must be a list of strings")
    return tuple(value)


def selector_path(selector: str) -> str:
    """Validate a pytest path and any explicit node ID without interpreting options."""
    path, *nodes = selector.split("::")
    portable_parts(path)
    if any(not NODE.fullmatch(node) for node in nodes):
        raise ConfigError("invalid pytest node in test selection")
    return path


def _environment(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, dict):
        raise ConfigError("test selection environment must be a table")
    for key, setting in value.items():
        if not ENV_KEY.fullmatch(key) or not isinstance(setting, str) or "\0" in setting:
            raise ConfigError("invalid test selection environment entry")
        if key.startswith(RESERVED_ENV_PREFIXES) or key in RESERVED_ENV_KEYS:
            raise ConfigError("test selection environment cannot override runner controls")
    return tuple(value.items())


def _selection(value: object) -> Selection:
    fields = {"name", "mode", "selectors", "platforms", "group", "producers", "environment"}
    if not isinstance(value, dict) or set(value) - fields:
        raise ConfigError("invalid test_tiers.selections entry")
    name, mode = value.get("name"), value.get("mode")
    if (
        not isinstance(name, str)
        or not LABEL.fullmatch(name)
        or not isinstance(mode, str)
        or mode not in MODES
    ):
        raise ConfigError("test selection requires a name and a valid mode")
    selectors = _strings(value.get("selectors"), "test selection selectors")
    if not selectors or len(set(selectors)) != len(selectors):
        raise ConfigError("test selection requires unique, nonempty selectors")
    platforms = _strings(value.get("platforms", []), "test selection platforms")
    if set(platforms) - PLATFORMS:
        raise ConfigError("test selection platforms must be linux or windows")
    producers = _strings(value.get("producers", []), "test selection producers")
    if any(not MODULE.fullmatch(name) for name in producers):
        raise ConfigError("test selection requires dotted producer module names")
    group = value.get("group")
    if group is not None and (not isinstance(group, str) or not LABEL.fullmatch(group)):
        raise ConfigError("test selection group must be a dependency group name")
    return Selection(
        name,
        mode,
        selectors,
        platforms,
        group,
        producers,
        _environment(value.get("environment", {})),
    )


def _check_path(root: Path, path: str, allowed: tuple[str, ...]) -> None:
    if not any(path == item or path.startswith(item + "/") for item in allowed):
        raise ConfigError("pytest selection is outside the declared test roots")
    selected = confined_path(root, path)
    if selected.is_dir():
        pending = [selected]
        while pending:
            for entry in pending.pop().iterdir():
                if is_link(entry):
                    raise ConfigError("pytest selection contains a symbolic link or reparse point")
                if entry.is_dir():
                    pending.append(entry)
    elif not selected.is_file() or selected.suffix != ".py":
        raise ConfigError("pytest selection must identify a Python test file or a directory")


def load_selections(root: Path, cfg: RepoConfig) -> dict[str, Selection]:
    """Validate the test tier manifest and confine every declared selector."""
    tiers = cfg.raw.get("test_tiers", {})
    if not isinstance(tiers, dict) or set(tiers) - {"roots", "selections"}:
        raise ConfigError("test_tiers must declare roots and selections")
    roots = _strings(tiers.get("roots", []), "test_tiers.roots")
    if any(not confined_path(root, item).is_dir() for item in roots):
        raise ConfigError("test_tiers.roots must identify directories")
    entries = tiers.get("selections", [])
    if not isinstance(entries, list):
        raise ConfigError("test_tiers.selections must be an array of tables")
    selections: dict[str, Selection] = {}
    checked: set[str] = set()
    for value in entries:
        entry = _selection(value)
        if entry.name in selections:
            raise ConfigError(f"duplicate test selection name: {entry.name}")
        if "windows" in entry.platforms and "windows" not in cfg.capabilities:
            raise ConfigError("Windows test selections require the windows capability")
        for selector in entry.selectors:
            path = selector_path(selector)
            if path not in checked:
                _check_path(root, path, roots)
                checked.add(path)
        selections[entry.name] = entry
    _check_evidence(cfg, selections)
    return selections


def _check_evidence(cfg: RepoConfig, selections: dict[str, Selection]) -> None:
    evidence = cfg.raw.get("contract_evidence", {})
    if not isinstance(evidence, dict) or set(evidence) - EVIDENCE_TYPES:
        raise ConfigError("contract_evidence must map known contract types to required selections")
    platforms = PLATFORMS if "windows" in cfg.capabilities else {"linux"}
    for kind, names in evidence.items():
        entries = _strings(names, "contract evidence selection names")
        covered: set[str] = set()
        for name in entries:
            entry = selections.get(name)
            if entry is None or entry.mode != "required":
                raise ConfigError(f"{kind} evidence must reference a required selection: {name}")
            covered.update(entry.platforms or platforms)
        if platforms - covered:
            raise ConfigError(f"{kind} evidence must cover {', '.join(sorted(platforms))}")


def _report_evidence_head(root: Path) -> None:
    run = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],  # noqa: S607
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if run.returncode:
        raise ConfigError("cannot identify the Git head for required contract evidence")
    sys.stdout.write(f"required contract Git head: {run.stdout.strip()} ({sys.platform})\n")


def check_test_tiers(root: Path, cfg: RepoConfig) -> list[Finding]:
    """Report manifest problems during conformance without executing tests."""
    try:
        load_selections(root, cfg)
    except ConfigError as exc:
        return [Finding("STD-010.test-tiers", ".repo-standard.toml", str(exc))]
    return []


def _run_pytest(root: Path, entry: Selection, selector: str, report: Path) -> int:
    env = dict(os.environ, **dict(entry.environment))
    env.pop("PYTEST_ADDOPTS", None)
    argv = ["uv", "run", "--locked"]
    if entry.group:
        argv.extend(("--group", entry.group))
    argv.extend(
        (
            "python",
            "-I",
            "-c",
            TEST_PROCESS,
            json.dumps(entry.producers),
            "-q",
            "-rs",
            "-o",
            "addopts=",
            "--strict-config",
            "--strict-markers",
            "--import-mode=importlib",
        )
    )
    if entry.mode == "collect":
        argv.append("--collect-only")
    else:
        argv.extend(("-m", "not live and not real and not realdata", "--junitxml", str(report)))
    argv.extend(("--", selector))
    return subprocess.run(argv, cwd=root, env=env, check=False).returncode  # noqa: S603


def _run_selector(root: Path, entry: Selection, selector: str) -> int:
    label = f"{entry.mode} {entry.name} ({selector})"
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "tests.xml"
        result = _run_pytest(root, entry, selector, report)
        if result:
            sys.stderr.write(f"{label} failed (exit {result})\n")
            return 4
        if entry.mode != "collect":
            # The report comes from the pytest process that just ran in this checkout.
            cases = ET.parse(report).findall(".//testcase") if report.is_file() else []  # noqa: S314
            if not cases or any(case.find("skipped") is not None for case in cases):
                sys.stderr.write(f"{label} produced missing or skipped execution evidence\n")
                return 4
    sys.stdout.write(f"{label} passed\n")
    return 0


def _run_selection(root: Path, entry: Selection) -> int:
    # macOS follows the Linux test selection for local development.
    platform = {"win32": "windows", "darwin": "linux"}.get(sys.platform, sys.platform)
    if entry.platforms and platform not in entry.platforms:
        sys.stdout.write(f"{entry.name} is scheduled only on {', '.join(entry.platforms)}\n")
        return 0
    for selector in entry.selectors:
        if result := _run_selector(root, entry, selector):
            return result
    return 0


def run_tiers(root: Path, mode: str, name: str | None = None) -> int:
    """Run declared collection, required evidence or a single explicit stage."""
    cfg = load_config(root)
    selections = load_selections(root, cfg)
    if mode == "stage":
        if name not in selections or selections[name].mode != "stage":
            raise ConfigError("stage-contract needs a declared stage selection name")
        return _run_selection(root, selections[name])
    modes = ("collect", "required") if mode == "all" else (mode,)
    if "required" in modes and cfg.raw.get("contract_evidence"):
        _report_evidence_head(root)
    for tier in modes:
        for entry in selections.values():
            if entry.mode == tier and (result := _run_selection(root, entry)):
                return result
    return 0


def run_contract_directory(root: Path, required_selector: str) -> int:
    """Run tests/contract after validating any selector delegated to the required tier."""
    if required_selector != BASE_CONTRACT:
        selector_path(required_selector)
        selections = load_selections(root, load_config(root))
        if not any(
            item.mode == "required" and required_selector in item.selectors
            for item in selections.values()
        ):
            raise ConfigError("additional contract path must appear in a required test selection")
    argv = ["uv", "run", "--locked", "pytest", "-m", "not live and not real", "--", BASE_CONTRACT]
    return subprocess.run(argv, cwd=root, check=False).returncode  # noqa: S603
