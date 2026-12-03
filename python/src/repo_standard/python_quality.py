"""Run pinned Python checks and ratchet individual diagnostics against Git."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from repo_standard.config import ConfigError, RepoConfig, load_config
from repo_standard.docs import standard_data
from repo_standard.findings import Finding
from repo_standard.ratchet import PYTHON_RULES, compare_baseline, load_baseline
from repo_standard.repo_files import list_files

LINT_RUNNER = "uv run --locked repo-standard task lint-python"
TYPE_RUNNER = "uv run --locked repo-standard task typecheck-python"
RUFF_RULES = re.compile(r"linter\.rules\.enabled = \[(.*?)\n\]", re.S)
RUFF_CODE = re.compile(r"\(([A-Z]+[0-9]+)\)")
MYPY_SOURCE = re.compile(r"^LOG:\s+Found source:\s+BuildSource\(path=(.+?), module=", re.M)


@dataclass(frozen=True)
class Diagnostic:
    """A normalized Ruff or mypy record."""

    path: Path
    line: int
    column: int
    code: str
    message: str


@dataclass(frozen=True)
class Scope:
    """A function or module and the source it owns."""

    name: str
    start: int
    end: int
    digest: str


def _tool(root: Path, argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["uv", "run", "--locked", *argv],  # noqa: S607
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _checked_output(root: Path, argv: list[str]) -> str:
    result = _tool(root, argv)
    if result.returncode:
        raise ConfigError(f"{argv[0]} could not determine its effective settings")
    return result.stdout


def _python_sources(root: Path, cfg: RepoConfig) -> set[Path]:
    prefix = cfg.python_layout + "/"
    return {
        root / rel
        for rel in list_files(root)
        if rel.startswith(prefix) and Path(rel).suffix in (".py", ".pyi")
    }


def _effective_rules(root: Path, file: Path, options: list[str]) -> set[str]:
    stdout = _checked_output(root, ["ruff", "check", "--show-settings", *options, str(file)])
    match = RUFF_RULES.search(stdout)
    if not match:
        raise ConfigError("unable to read Ruff's enabled rules")
    return set(RUFF_CODE.findall(match[1]))


def _ruff_scope(root: Path, sources: set[Path]) -> None:
    selected = {
        (root / path).resolve()
        for path in _checked_output(root, ["ruff", "check", "--show-files", "."]).splitlines()
    }
    if not sources <= selected:
        raise ConfigError("Ruff omits files under the declared Python source layout")
    if not selected:
        raise ConfigError("Ruff selected no files")
    config = standard_data() / "template/.standard/ruff.toml"
    required = _effective_rules(root, min(selected), ["--config", str(config)])
    checked: set[Path] = set()
    for file in sorted(selected):
        provider = next(
            (
                parent
                for parent in file.parents
                if any(
                    (parent / name).is_file()
                    for name in (".ruff.toml", "ruff.toml", "pyproject.toml")
                )
            ),
            root,
        )
        if provider not in checked and not required <= _effective_rules(root, file, []):
            raise ConfigError("effective Ruff settings remove required rules")
        checked.add(provider)


def _mypy_scope(root: Path, sources: set[Path], result: str) -> None:
    selected = {(root / ast.literal_eval(path)).resolve() for path in MYPY_SOURCE.findall(result)}
    if not selected or not sources <= selected:
        raise ConfigError("mypy omits files under the declared Python source layout")


def _diagnostics(tool: str, root: Path, stdout: str) -> list[Diagnostic]:
    records: list[dict[str, Any]] = (
        json.loads(stdout) if tool == "ruff" else [json.loads(line) for line in stdout.splitlines()]
    )
    result: list[Diagnostic] = []
    for entry in records:
        if tool == "ruff":
            path, line, column = (
                entry["filename"],
                entry["location"]["row"],
                entry["location"]["column"],
            )
        else:
            if entry["severity"] != "error":
                continue
            path, line, column = entry["file"], entry["line"], entry["column"]
        result.append(
            Diagnostic((root / path).resolve(), line, column, entry["code"], entry["message"])
        )
    return result


def _check_tool(root: Path, cfg: RepoConfig, tool: str) -> tuple[str, list[Diagnostic]]:
    pins = tomllib.loads((standard_data() / "standard/toolchain.toml").read_text(encoding="utf-8"))
    version = pins["python"][tool]
    if _checked_output(root, [tool, "--version"]).split()[:2] != [tool, version]:
        raise ConfigError(f"{tool} runtime differs from its pinned version")
    sources = _python_sources(root, cfg)
    if tool == "ruff":
        _ruff_scope(root, sources)
        result = _tool(root, ["ruff", "check", "--no-fix", "--output-format", "json", "."])
    else:
        result = _tool(
            root,
            [
                "mypy",
                "--strict",
                "--config-file",
                "pyproject.toml",
                "--output",
                "json",
                "--no-incremental",
                "-v",
            ],
        )
    if result.returncode not in (0, 1):
        raise ConfigError(f"{tool} could not check the project (exit {result.returncode})")
    if tool == "mypy":
        _mypy_scope(root, sources, result.stderr)
    diagnostics = _diagnostics(tool, root, result.stdout)
    if bool(result.returncode) != bool(diagnostics):
        raise ConfigError(f"{tool} exit and diagnostic report disagree")
    return version, diagnostics


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _scopes(text: str) -> list[Scope]:
    lines = text.splitlines()
    scopes = [Scope("<module>", 1, len(lines), _digest(text))]

    def visit(node: ast.AST, prefix: str = "") -> None:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            prefix = f"{prefix}.{node.name}" if prefix else node.name
            start = min((item.lineno for item in node.decorator_list), default=node.lineno)
            end = node.end_lineno or start
            scopes.append(Scope(prefix, start, end, _digest("\n".join(lines[start - 1 : end]))))
        for child in ast.iter_child_nodes(node):
            visit(child, prefix)

    # A syntax diagnostic with no valid AST still belongs to the whole module.
    with suppress(SyntaxError):
        visit(ast.parse(text))
    return scopes


def _base_scope_digests(root: Path, ref: str, rel: str) -> set[tuple[str, str]]:
    result = subprocess.run(  # noqa: S603
        ["git", "show", f"{ref}:{rel}"],  # noqa: S607
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        return set()
    return {(scope.name, scope.digest) for scope in _scopes(result.stdout.decode("utf-8"))}


def _finding(
    tool: str, version: str, diagnostic: Diagnostic, rel: str, scope: Scope, text: str
) -> Finding:
    line = text.splitlines()[diagnostic.line - 1].strip()
    detail = _digest(
        f"{version}|{diagnostic.code}|{scope.name}|{line}|{diagnostic.column}|{diagnostic.message}"
    )
    return Finding(
        PYTHON_RULES[tool],
        rel,
        f"line {diagnostic.line}: {diagnostic.code}: {diagnostic.message}",
        detail=detail,
    )


def _base_ref() -> str | None:
    ref = os.environ.get("REPO_STANDARD_BASE")
    if not ref and (branch := os.environ.get("GITHUB_BASE_REF")):
        ref = f"origin/{branch}"
    if not ref and os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        raise ConfigError("pull request Python ratchet requires a readable base ref")
    return ref


def _ratcheted(
    root: Path,
    cfg: RepoConfig,
    tool: str,
    version: str,
    diagnostics: list[Diagnostic],
    *,
    enumerate_all: bool,
) -> list[Finding]:
    ref = _base_ref()
    baseline = load_baseline(root, cfg.baseline_path)
    change = compare_baseline(root, cfg.baseline_path, ref, cfg=cfg) if ref else None
    ancestor = change.ancestor if change is not None else "HEAD"
    if ancestor is None:
        raise ConfigError("cannot determine the Python ratchet merge base")
    if change is not None and isinstance(change.protected, set):
        baseline &= change.protected
    found = list(change.findings) if change is not None else []
    initial = change.initialization[tool] if change and change.initialization is not None else None
    observed: set[str] = set()
    source: dict[str, tuple[str, list[Scope], set[tuple[str, str]]]] = {}
    seen: Counter[str] = Counter()
    for diagnostic in diagnostics:
        rel = diagnostic.path.relative_to(root).as_posix()
        if rel not in source:
            text = diagnostic.path.read_text(encoding="utf-8")
            source[rel] = text, _scopes(text), _base_scope_digests(root, ancestor, rel)
        text, scopes, before = source[rel]
        scope = next(item for item in reversed(scopes) if item.start <= diagnostic.line <= item.end)
        finding = _finding(tool, version, diagnostic, rel, scope, text)
        key = finding.fingerprint
        seen[key] += 1
        if seen[key] > 1:
            finding = replace(finding, detail=f"{finding.detail}-{seen[key]}")
        observed.add(finding.fingerprint)
        if (
            enumerate_all
            or (initial is None and finding.fingerprint not in baseline)
            or (scope.name, scope.digest) not in before
        ):
            found.append(finding)
    if initial is not None and not enumerate_all:
        if initial != observed:
            found.append(
                Finding(
                    "STD-020.baseline-init-mismatch",
                    cfg.baseline_path,
                    f"{tool} baseline initialization must match the PR head exactly "
                    f"({len(observed - initial)} missing, {len(initial - observed)} extra)",
                )
            )
        elif not found:
            sys.stdout.write(
                f"PR performs {tool} baseline initialization ({len(observed)} findings)\n"
            )
    return found


def run_python_check(root: Path, tool: str, extra: list[str]) -> int:
    """Keep normal checks strict and offer an opt-in per-finding ratchet."""
    root = root.resolve()
    cfg = load_config(root)
    enabled = cfg.raw.get("checks", {}).get("python_ratchet", False)
    if not isinstance(enabled, bool) or extra not in ([], ["fingerprints"]):
        raise ConfigError("invalid Python ratchet setting or task argument")
    try:
        if not enabled and not extra:
            args = ["ruff", "check", "--no-fix", "."] if tool == "ruff" else ["mypy"]
            result = _tool(root, args)
            sys.stdout.write(result.stdout)
            sys.stderr.write(result.stderr)
            return result.returncode
        version, diagnostics = _check_tool(root, cfg, tool)
        findings = _ratcheted(root, cfg, tool, version, diagnostics, enumerate_all=bool(extra))
    except ConfigError:
        raise
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        StopIteration,
        SyntaxError,
    ) as exc:
        raise ConfigError(f"{tool} ratchet could not complete its checks") from exc
    for finding in findings:
        sys.stdout.write(json.dumps(finding.as_dict()) + "\n")
    return 4 if findings else 0
