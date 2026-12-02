"""STD-050: MCP tool-name prefixes and environment-variable prefixes against the registry."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from repo_standard.config import RepoConfig
from repo_standard.docs import standard_data
from repo_standard.findings import Finding
from repo_standard.repo_files import list_files, read_text

ENV_PATTERN = re.compile(
    r"""(?:environ(?:\.get)?\(|environ\[|getenv\(|env::var\(|env::var_os\(|setenv\()\s*["']([A-Z][A-Z0-9_]{2,})["']"""
)
MCP_PATTERNS = (
    re.compile(r"""@\w*\.tool\([^)]*name\s*=\s*["'](\w+)["']"""),
    re.compile(r"""@\w*mcp\w*\.tool\(\)\s*\n(?:async )?def (\w+)"""),
    re.compile(r"""["']name["']\s*:\s*["']([a-z][a-z0-9]*_[a-z0-9_]+)["']"""),
)


ENV_REGISTRY = "REPO_STANDARD_REGISTRY"


def load_registry(path: Path | None = None) -> dict[str, Any]:
    """Load a supplied registry, else ``$REPO_STANDARD_REGISTRY``, else the bundled generic one."""
    chosen = path or (Path(os.environ[ENV_REGISTRY]) if os.environ.get(ENV_REGISTRY) else None)
    if chosen is None:
        chosen = standard_data() / "standard" / "namespaces.toml"
    return tomllib.loads(chosen.read_text(encoding="utf-8"))


def registry_supplied(path: Path | None = None) -> bool:
    """Return True when a private registry was supplied explicitly."""
    return path is not None or bool(os.environ.get(ENV_REGISTRY))


def find_entry(registry: dict[str, Any], repo: str) -> dict[str, Any] | None:
    """Return the registry entry for ``repo`` (case-insensitive) or None."""
    for entry in registry["repos"]:
        if entry["repo"].lower() == repo.lower():
            return dict(entry)
    return None


def check_registry_consistency(registry: dict[str, Any]) -> list[Finding]:
    """Detect two repositories sharing a prefix (also via deprecated aliases)."""
    seen: dict[str, str] = {}
    findings: list[Finding] = []
    for entry in registry["repos"]:
        prefixes = [entry.get("mcp_prefix", ""), *entry.get("mcp_extra_prefixes", [])]
        for prefix in filter(None, prefixes):
            if seen.setdefault(prefix, entry["repo"]) != entry["repo"]:
                findings.append(
                    Finding(
                        "STD-050.registry-collision",
                        "standard/namespaces.toml",
                        f"prefix {prefix} claimed twice",
                        detail=prefix,
                    )
                )
        envs = entry.get("env_prefix", "")
        if envs and seen.setdefault("env:" + envs, entry["repo"]) != entry["repo"]:
            findings.append(
                Finding(
                    "STD-050.registry-collision",
                    "standard/namespaces.toml",
                    f"env prefix {envs} claimed twice",
                    detail=envs,
                )
            )
    return findings


def scan_names(root: Path) -> tuple[set[str], set[str]]:
    """Return (mcp tool names, environment variable names) found in Python and Rust sources."""
    tools: set[str] = set()
    envs: set[str] = set()
    for rel in list_files(root):
        if not rel.endswith((".py", ".rs")) or "/tests/" in rel or rel.startswith("tests/"):
            continue
        text = read_text(root, rel)
        envs.update(ENV_PATTERN.findall(text))
        for pattern in MCP_PATTERNS:
            tools.update(pattern.findall(text))
    return tools, envs


def _declared_entry(cfg: RepoConfig, repo: str) -> dict[str, Any]:
    """Build an entry from the prefixes the repository declares itself."""
    return {"repo": repo, "mcp_prefix": cfg.mcp_prefix, "env_prefix": cfg.env_prefix}


def check_names(
    root: Path, cfg: RepoConfig, repo: str, registry_path: Path | None = None
) -> list[Finding]:
    """Check names in code against the registry entry, or the declared prefixes without one."""
    registry = load_registry(registry_path)
    entry = find_entry(registry, repo)
    findings: list[Finding] = []
    if entry is None:
        if registry_supplied(registry_path):
            return [
                Finding(
                    "STD-050.unregistered",
                    ".repo-standard.toml",
                    f"repository {repo} is not in the supplied namespace registry",
                    detail=repo,
                )
            ]
        entry = _declared_entry(cfg, repo)
    else:
        if cfg.env_prefix.rstrip("_") != entry.get("env_prefix", "").rstrip("_"):
            findings.append(
                Finding(
                    "STD-050.env-prefix-config",
                    ".repo-standard.toml",
                    "env_prefix differs from the registry",
                    detail="env_prefix",
                )
            )
        if cfg.mcp_prefix != entry.get("mcp_prefix", ""):
            findings.append(
                Finding(
                    "STD-050.mcp-prefix-config",
                    ".repo-standard.toml",
                    "mcp_prefix differs from the registry",
                    detail="mcp_prefix",
                )
            )
    tools, envs = scan_names(root)
    generic = set(registry.get("generic_env", []))
    prefixes = [
        entry.get("mcp_prefix", ""),
        *entry.get("mcp_extra_prefixes", []),
        *entry.get("mcp_deprecated_aliases", []),
    ]
    prefixes = [p for p in prefixes if p]
    for name in sorted(tools):
        if not prefixes or not name.startswith(tuple(prefixes)):
            findings.append(
                Finding(
                    "STD-050.mcp-name",
                    "(sources)",
                    f"MCP tool name {name} is outside the registered prefixes",
                    detail=name,
                )
            )
    env_prefix = entry.get("env_prefix", "").rstrip("_")
    for name in sorted(envs):
        if name in generic or (env_prefix and name.startswith(env_prefix + "_")):
            continue
        findings.append(
            Finding(
                "STD-050.env-name",
                "(sources)",
                f"environment variable {name} is outside the registered prefix",
                detail=name,
            )
        )
    return findings


def namespaces_markdown(registry: dict[str, Any]) -> str:
    """Render ``docs/NAMESPACES.md`` from the registry (the file is generated, never hand-edited)."""
    lines = [
        "<!-- Generated from standard/namespaces.toml by `repo-standard namespaces`. Do not edit. -->",
        "# Namespace registry",
        "",
        "This is the generic mechanism. The inventory of real repositories is private and is supplied"
        " to the checker with `--registry FILE` or `REPO_STANDARD_REGISTRY`. Without it, the checker"
        " validates source code against the prefixes declared in `.repo-standard.toml`.",
        "",
        "Every MCP server owns one tool-name prefix and every tool reads only environment variables"
        " with its own prefix. Two repositories never share a prefix. Deprecated aliases stay for at"
        " least one release and 90 days.",
        "",
        "| Repository | MCP prefix | Deprecated aliases | Extra prefixes | Env prefix | Status | Note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for e in registry["repos"]:
        cells = [
            e["repo"],
            f"`{e['mcp_prefix']}`" if e.get("mcp_prefix") else "-",
            ", ".join(f"`{a}`" for a in e.get("mcp_deprecated_aliases", [])) or "-",
            ", ".join(f"`{a}`" for a in e.get("mcp_extra_prefixes", [])) or "-",
            f"`{e['env_prefix']}`",
            e["status"],
            e.get("note", "").replace("|", "/") or "-",
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines += [
        "",
        "Status: `active` = verified in code, `planned` = target namespace not yet in code,"
        " `reserved` = reserved for a new repository, `legacy` = frozen, covered by exceptions.",
        "",
        "Generic variables that need no prefix: "
        + ", ".join(f"`{g}`" for g in registry["generic_env"])
        + ".",
        "",
        "Change the registry through a PR to agent-repo-template (a standard release).",
        "",
    ]
    return "\n".join(lines)
