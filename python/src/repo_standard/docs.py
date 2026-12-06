"""STD-010: required files, AGENTS.md sections, placeholders, docs links."""

from __future__ import annotations

import re
import subprocess
import tomllib
from importlib import resources
from pathlib import Path

from repo_standard.aggregates import OUTPUTS, check_outputs, render_docs
from repo_standard.config import ConfigError, RepoConfig
from repo_standard.docs_check import check_tree
from repo_standard.findings import Finding
from repo_standard.navigation import check_navigation
from repo_standard.repo_files import list_files, read_text

PLACEHOLDER = re.compile(r"(<PROJECT>|<OWNER>|TODO\(owner\)|@\{|@%|%@)")
HEADING = re.compile(r"^##\s+(.*?)\s*$", re.M)


def standard_data() -> Path:
    """Return the directory with the bundled standard data (rules, manifest, template)."""
    here = Path(str(resources.files("repo_standard")))
    bundled = here / "_data"
    if bundled.is_dir():
        return bundled
    return here.parents[2]  # source checkout: repository root


def load_rules() -> dict[str, object]:
    """Load ``standard/rules.toml`` from the bundled standard."""
    path = standard_data() / "standard" / "rules.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def check_required_files(root: Path, cfg: RepoConfig) -> list[Finding]:
    """Return findings for missing required files, by profile."""
    rules = load_rules()
    required = dict(rules["required_files"])  # type: ignore[call-overload]
    names = [*required["all"], *required[cfg.forge]]
    if cfg.has_rust:
        names += list(required["rust"])
    return [
        Finding("STD-010.missing-file", name, "required file is missing")
        for name in names
        if not (cfg.generated_aggregates and name in OUTPUTS) and not (root / name).is_file()
    ]


def check_agents(root: Path, cfg: RepoConfig) -> list[Finding]:
    """Check AGENTS.md sections and size, and the CLAUDE.md pointer."""
    findings: list[Finding] = []
    agents = root / "AGENTS.md"
    if agents.is_file():
        text = read_text(root, "AGENTS.md")
        have = {m.group(1).strip() for m in HEADING.finditer(text)}
        rules = load_rules()
        sections = dict(rules["agents_sections"])  # type: ignore[call-overload]
        required = list(sections["required"])
        if cfg.generated_aggregates:
            required.extend(sections["generated_aggregates"])
        for section in required:
            if section not in have:
                findings.append(
                    Finding(
                        "STD-010.agents-section",
                        "AGENTS.md",
                        f"missing section '{section}'",
                        detail=section,
                    )
                )
        lines = len(text.splitlines())
        if lines > cfg.agents_max_lines:
            findings.append(
                Finding(
                    "STD-010.agents-size",
                    "AGENTS.md",
                    f"{lines} lines exceeds {cfg.agents_max_lines}",
                )
            )
    claude = root / "CLAUDE.md"
    if claude.is_file() and read_text(root, "CLAUDE.md") != "@AGENTS.md\n":
        findings.append(
            Finding("STD-010.claude-pointer", "CLAUDE.md", "must contain exactly '@AGENTS.md'")
        )
    return findings


def check_placeholders(root: Path) -> list[Finding]:
    """Find unresolved template placeholders in Markdown, TOML and YAML files."""
    findings: list[Finding] = []
    for rel in list_files(root):
        if not rel.endswith((".md", ".toml", ".yml", ".yaml", ".txt")):
            continue
        if rel.startswith(("docs/adr/",)) or rel == "docs/NAMESPACES.md":
            continue
        if PLACEHOLDER.search(read_text(root, rel)):
            findings.append(
                Finding(
                    "STD-010.placeholder", rel, "unresolved template placeholder or TODO(owner)"
                )
            )
    return findings


def check_links(root: Path, cfg: RepoConfig | None = None) -> list[Finding]:
    """Check links, anchors and configured navigation."""
    findings: list[Finding] = []
    generated = None
    if cfg is not None and cfg.generated_aggregates:
        try:
            generated = render_docs(root, cfg)
            findings.extend(check_outputs(root, generated))
        except (ConfigError, OSError, UnicodeError, subprocess.CalledProcessError) as exc:
            return [Finding("STD-010.aggregate-input", "docs/", str(exc))]
    for problem in check_tree(
        root, forge=cfg.forge if cfg is not None else "github", generated=generated
    ):
        path = problem.split(":", 1)[0]
        findings.append(Finding("STD-010.docs-link", path, problem, detail=problem))
    return findings + (check_navigation(root, cfg) if cfg is not None else [])
