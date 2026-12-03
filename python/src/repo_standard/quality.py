"""Validate the mandatory Just graph and execute declared repository checks."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from repo_standard.config import ConfigError, load_config
from repo_standard.python_quality import LINT_RUNNER, TYPE_RUNNER
from repo_standard.test_tiers import load_selections

MANDATORY = (
    "conformance",
    "fmt-check",
    "lint",
    "typecheck",
    "test",
    "contract",
    "doctest",
    "docs",
    "data",
    "secrets",
    "deny",
    "build",
    "smoke",
)
LOCAL_RUNNER = "uv run --locked repo-standard task repo-checks"
TIERS_RUNNER = "uv run --locked repo-standard task test-tiers"
JUST = ("uvx", "--no-config", "--from", "rust-just==1.43.1", "just")
SKIPPED = re.compile(r"^\s*skip:", re.IGNORECASE | re.MULTILINE)
SKIP_EXIT = 77


def load_graph(root: Path) -> dict[str, Any]:
    """Ask the pinned Just parser to resolve imports and recipe dependencies."""
    result = subprocess.run(  # noqa: S603
        [*JUST, "--justfile", str(root / "justfile"), "--dump", "--dump-format", "json"],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode:
        sys.stderr.write(result.stderr)
        raise ConfigError("unable to parse the repository justfile")
    graph = json.loads(result.stdout)
    if graph["settings"]["allow_duplicate_recipes"]:
        raise ConfigError("the repository justfile must disallow duplicate recipes")
    recipes: dict[str, Any] = graph["recipes"]
    return recipes


def _validate_recipe(name: str, recipes: dict[str, Any]) -> None:
    recipe = recipes.get(name)
    if recipe is None:
        raise ConfigError(f"missing required recipe: {name}")
    if recipe["parameters"] or (not recipe["body"] and not recipe["dependencies"]):
        raise ConfigError(f"required recipe must be runnable without arguments: {name}")
    if any(
        attribute in ("linux", "macos", "unix", "windows") for attribute in recipe["attributes"]
    ):
        raise ConfigError(f"required recipe must not be platform-conditional: {name}")


def _dependencies(recipe: dict[str, Any]) -> list[str]:
    return [dep["recipe"] for dep in recipe["dependencies"] if not dep["arguments"]]


def _validate_local_dependencies(recipes: dict[str, Any], required: tuple[str, ...]) -> None:
    pending = list(required)
    visited: set[str] = set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        if name in ("check", "repo-checks", "release-check"):
            raise ConfigError(f"required repository checks cannot depend on {name}")
        visited.add(name)
        pending.extend(dep["recipe"] for dep in recipes[name]["dependencies"])


def _validate_graph(recipes: dict[str, Any], required: tuple[str, ...]) -> None:
    mandatory = (*MANDATORY, "repo-checks") if required or "repo-checks" in recipes else MANDATORY
    for name in ("check", *mandatory, *required):
        _validate_recipe(name, recipes)
    dependencies = _dependencies(recipes["check"])
    if tuple(name for name in dependencies if name in mandatory) != mandatory:
        raise ConfigError("just check must depend on all mandatory recipes in standard order")
    if set(dependencies) & set(required):
        raise ConfigError("attach required repository checks through repo-checks only")
    if "repo-checks" in mandatory and (
        recipes["repo-checks"]["body"] != [[LOCAL_RUNNER]] or recipes["repo-checks"]["dependencies"]
    ):
        raise ConfigError(f"repo-checks must run exactly: {LOCAL_RUNNER}")
    _validate_local_dependencies(recipes, required)


def _run_required(root: Path, name: str) -> bool:
    result = subprocess.run(  # noqa: S603
        [*JUST, "--justfile", str(root / "justfile"), name],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    sys.stdout.write(result.stdout)
    if result.returncode == SKIP_EXIT or SKIPPED.search(result.stdout):
        sys.stderr.write(f"required repository check skipped: {name}\n")
    elif result.returncode:
        sys.stderr.write(f"required repository check failed: {name} (exit {result.returncode})\n")
    else:
        sys.stdout.write(f"required repository check passed: {name}\n")
        return True
    return False


def run_quality(root: Path, *, execute: bool) -> int:
    """Verify the graph and optionally execute each required repository recipe."""
    root = root.resolve()
    cfg = load_config(root)
    required = cfg.required_checks
    graph = load_graph(root)
    _validate_graph(graph, required)
    tiers = load_selections(root, cfg)
    if (
        any(entry.mode != "stage" for entry in tiers.values())
        and [TIERS_RUNNER] not in graph["contract"]["body"]
    ):
        raise ConfigError(f"the contract recipe must include: {TIERS_RUNNER}")
    if cfg.raw.get("checks", {}).get("python_ratchet"):
        for recipe, command in (("lint", LINT_RUNNER), ("typecheck", TYPE_RUNNER)):
            if [command] not in graph[recipe]["body"]:
                raise ConfigError(f"the {recipe} recipe must include: {command}")
    if not execute:
        return 0
    results = [_run_required(root, name) for name in required]
    return 0 if all(results) else 4
