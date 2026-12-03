"""STD-001 and STD-040: pins, floating references, copied platform helpers, import hacks."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from repo_standard.docs import standard_data
from repo_standard.findings import Finding
from repo_standard.repo_files import list_files, read_text

USES = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", re.M)
SHA40 = re.compile(r"^[0-9a-f]{40}$")
IMPORT_HACK = re.compile(r"(PYTHONPATH|cd python/src|sys\.path\.(insert|append))")
PLATFORM_COPY_FILES = {"envelope.py", "errors.py"}


def check_workflow_pins(root: Path, expect_sha: str | None) -> list[Finding]:
    """Every ``uses:`` must be a full commit SHA (local ``./`` references are allowed)."""
    findings: list[Finding] = []
    for rel in list_files(root):
        if not rel.startswith((".github/workflows/", ".forgejo/workflows/")) or not rel.endswith(
            (".yml", ".yaml")
        ):
            continue
        for ref in USES.findall(read_text(root, rel)):
            if ref.startswith("./") or ref.startswith("docker://"):
                continue
            _, _, version = ref.partition("@")
            if not SHA40.match(version):
                findings.append(
                    Finding(
                        "STD-001.floating-ref",
                        rel,
                        f"action {ref.split('@')[0]} is not pinned to a full commit SHA",
                        detail=ref,
                    )
                )
            elif expect_sha and "agent-repo-template" in ref and version != expect_sha:
                findings.append(
                    Finding(
                        "STD-001.standard-pin",
                        rel,
                        "reusable workflow pin differs from the expected standard SHA",
                        detail=ref,
                    )
                )
    return findings


def _check_python_settings(tool_cfg: dict[str, Any]) -> list[Finding]:
    path = "pyproject.toml"
    findings: list[Finding] = []
    ruff = tool_cfg.get("ruff", {})
    if ruff.get("extend") != ".standard/ruff.toml":
        findings.append(
            Finding("STD-020.ruff-extend", path, "[tool.ruff] must extend .standard/ruff.toml")
        )
    select = ruff.get("lint", {}).get("select", ruff.get("select"))
    if select is not None:
        standard = standard_data() / "template/.standard/ruff.toml"
        required = set(tomllib.loads(standard.read_text(encoding="utf-8"))["lint"]["select"])
        if not isinstance(select, list) or not ({"ALL"} & set(select) or required <= set(select)):
            findings.append(
                Finding(
                    "STD-020.ruff-select", path, "Ruff select must preserve standard rule families"
                )
            )
    mypy = tool_cfg.get("mypy", {})
    if mypy.get("strict") is not True:
        findings.append(Finding("STD-020.mypy-strict", path, "mypy strict mode is required"))
    if any(
        mypy.get(key) for key in ("ignore_errors", "ignore_missing_imports", "disable_error_code")
    ) or mypy.get("follow_imports") in ("skip", "silent"):
        findings.append(
            Finding(
                "STD-020.mypy-scope", path, "global mypy settings suppress required diagnostics"
            )
        )
    return findings


def check_tool_pins(root: Path) -> list[Finding]:
    """Compare rendered Python toolchain and dependency pins with the standard."""
    toolchain = tomllib.loads(
        (standard_data() / "standard" / "toolchain.toml").read_text(encoding="utf-8")
    )
    pins = toolchain["python"]
    rendered = root / ".standard" / "toolchain.toml"
    findings: list[Finding] = []
    if rendered.is_file():
        declared = tomllib.loads(rendered.read_text(encoding="utf-8")).get("python", {})
        findings.extend(
            Finding(
                "STD-020.toolchain-pin",
                ".standard/toolchain.toml",
                f"{tool} must match the standard pin {want}",
                detail=tool,
            )
            for tool, want in pins.items()
            if declared.get(tool) != want
        )
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return findings
    text = pyproject.read_text(encoding="utf-8")
    for tool in ("ruff", "mypy", "pytest", "pre-commit"):
        match = re.search(rf'"{re.escape(tool)}==([^"]+)"', text)
        if match is None:
            findings.append(
                Finding(
                    "STD-020.tool-pin",
                    "pyproject.toml",
                    f"{tool} is not pinned exactly",
                    detail=tool,
                )
            )
        elif match.group(1) != pins[tool]:
            findings.append(
                Finding(
                    "STD-020.tool-pin",
                    "pyproject.toml",
                    f"{tool}=={match.group(1)} differs from the standard pin {pins[tool]}",
                    detail=tool,
                )
            )
    data = tomllib.loads(text)
    tool_cfg = data.get("tool", {})
    findings.extend(_check_python_settings(tool_cfg))
    if not (root / "uv.lock").is_file():
        findings.append(Finding("STD-020.lock-missing", "uv.lock", "uv.lock must be committed"))
    if (root / "Cargo.toml").is_file() and not (root / "Cargo.lock").is_file():
        findings.append(
            Finding("STD-020.lock-missing", "Cargo.lock", "Cargo.lock must be committed")
        )
    return findings


def check_uv_sources(root: Path) -> list[Finding]:
    """No branch pins, path sources or editables for cross-repository dependencies."""
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return []
    sources = (
        tomllib.loads(pyproject.read_text(encoding="utf-8"))
        .get("tool", {})
        .get("uv", {})
        .get("sources", {})
    )
    findings: list[Finding] = []
    for name, spec in sources.items():
        if not isinstance(spec, dict):
            continue
        if "path" in spec or spec.get("editable"):
            findings.append(
                Finding(
                    "STD-040.path-source",
                    "pyproject.toml",
                    f"uv source {name} uses a path or editable install",
                    detail=name,
                )
            )
        if "git" in spec and not ("tag" in spec or "rev" in spec):
            findings.append(
                Finding(
                    "STD-040.branch-pin",
                    "pyproject.toml",
                    f"uv source {name} is not pinned to a tag or revision",
                    detail=name,
                )
            )
    return findings


def check_copied_platform(root: Path) -> list[Finding]:
    """Flag directories that look like a copied platform helper, and import hacks."""
    findings: list[Finding] = []
    files = list_files(root)
    by_dir: dict[str, set[str]] = {}
    for rel in files:
        parent, _, name = rel.rpartition("/")
        by_dir.setdefault(parent, set()).add(name)
    for parent, names in by_dir.items():
        base = parent.rsplit("/", 1)[-1]
        if names >= PLATFORM_COPY_FILES and ("platform" in base) and "agent_platform" not in base:
            findings.append(
                Finding(
                    "STD-040.copied-platform",
                    parent,
                    "copy of platform helpers; import the shared runtime package instead",
                    detail=parent,
                )
            )
    for rel in files:
        if rel.endswith(
            (".md", ".py", ".toml", ".yml", ".yaml", "justfile")
        ) and not rel.startswith(
            ("docs/adr/", "docs/coding-style", "docs/PLATFORM", "docs/NAMESPACES")
        ):
            if rel.endswith("dependencies.py") or "/tests/" in rel or rel.startswith("tests/"):
                continue
            if IMPORT_HACK.search(read_text(root, rel)):
                findings.append(
                    Finding(
                        "STD-040.import-hack",
                        rel,
                        "PYTHONPATH, sys.path or 'cd python/src' hack",
                        detail=rel,
                    )
                )
    return findings
