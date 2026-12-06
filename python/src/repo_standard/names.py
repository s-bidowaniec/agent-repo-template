"""STD-050: MCP tool-name prefixes and environment-variable prefixes against the registry."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from repo_standard.config import ConfigError, RepoConfig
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


ENV_NAMESPACES = "REPO_STANDARD_NAMESPACES"
LEGACY_ENV_REGISTRY = "REPO_STANDARD_REGISTRY"
PUBLIC_REGISTRY = "standard/namespaces.toml"


def overlay_path(root: Path, cfg: RepoConfig | None, explicit: Path | None = None) -> Path | None:
    """Resolve the overlay from the command line, environment, or repository config."""
    env = os.environ.get(ENV_NAMESPACES) or os.environ.get(LEGACY_ENV_REGISTRY)
    if explicit is not None:
        return explicit
    if env:
        return Path(env)
    return root / cfg.namespaces if cfg and cfg.namespaces else None


def _strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _valid_entry(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("repo"), str)
        and bool(entry["repo"].strip())
        and all(
            isinstance(entry.get(key, ""), str)
            for key in ("mcp_prefix", "env_prefix", "status", "note")
        )
        and all(
            _strings(entry.get(key, [])) for key in ("mcp_extra_prefixes", "mcp_deprecated_aliases")
        )
    )


def load_registry(path: Path | None = None) -> dict[str, Any]:
    """Load the bundled public registry and append allocations from an optional overlay."""
    registry = tomllib.loads((standard_data() / PUBLIC_REGISTRY).read_text(encoding="utf-8"))
    if path is None:
        return registry
    try:
        overlay = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError("namespace overlay must be a readable UTF-8 TOML file") from exc
    if overlay.get("schema_version", registry["schema_version"]) != registry["schema_version"]:
        raise ConfigError("unsupported schema_version in namespace overlay")
    repos = overlay.get("repos", [])
    generic_env = overlay.get("generic_env", [])
    if not isinstance(repos, list) or not all(_valid_entry(entry) for entry in repos):
        raise ConfigError("namespace overlay must contain valid [[repos]] entries")
    if not _strings(generic_env):
        raise ConfigError("namespace overlay generic_env must be an array of strings")
    registry["repos"].extend(repos)
    registry["generic_env"] = list(dict.fromkeys([*registry["generic_env"], *generic_env]))
    return registry


def find_entry(registry: dict[str, Any], repo: str) -> dict[str, Any] | None:
    """Return the registry entry for ``repo`` (case-insensitive) or None."""
    for entry in registry["repos"]:
        if entry["repo"].lower() == repo.lower():
            return dict(entry)
    return None


def check_registry_consistency(registry: dict[str, Any]) -> list[Finding]:
    """Detect duplicate repositories and shared prefixes, including deprecated aliases."""
    repos: set[str] = set()
    seen: dict[str, str] = {}
    findings: list[Finding] = []
    for entry in registry["repos"]:
        repo_key = entry["repo"].lower()
        if repo_key in repos:
            findings.append(
                Finding(
                    "STD-050.registry-collision",
                    PUBLIC_REGISTRY,
                    f"repository {entry['repo']} registered twice",
                    detail=repo_key,
                )
            )
        repos.add(repo_key)
        prefixes = [
            entry.get("mcp_prefix", ""),
            *entry.get("mcp_extra_prefixes", []),
            *entry.get("mcp_deprecated_aliases", []),
        ]
        for prefix in filter(None, prefixes):
            if seen.setdefault(prefix, entry["repo"]) != entry["repo"]:
                findings.append(
                    Finding(
                        "STD-050.registry-collision",
                        PUBLIC_REGISTRY,
                        f"prefix {prefix} claimed twice",
                        detail=prefix,
                    )
                )
        envs = entry.get("env_prefix", "").rstrip("_")
        if envs and seen.setdefault("env:" + envs, entry["repo"]) != entry["repo"]:
            findings.append(
                Finding(
                    "STD-050.registry-collision",
                    PUBLIC_REGISTRY,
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
    path = overlay_path(root, cfg, registry_path)
    try:
        registry = load_registry(path)
    except ConfigError as exc:
        return [Finding("STD-050.registry", ".repo-standard.toml", str(exc))]
    findings = check_registry_consistency(registry)
    entry = find_entry(registry, repo)
    if entry is None:
        if path is not None:
            return [
                *findings,
                Finding(
                    "STD-050.unregistered",
                    ".repo-standard.toml",
                    f"repository {repo} is not in the supplied namespace registry",
                    detail=repo,
                ),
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
        planned = entry.get("status") == "planned" and not cfg.mcp_prefix
        if not planned and cfg.mcp_prefix != entry.get("mcp_prefix", ""):
            findings.append(
                Finding(
                    "STD-050.mcp-prefix-config",
                    ".repo-standard.toml",
                    "mcp_prefix differs from the registry",
                    detail="mcp_prefix",
                )
            )
    return findings + _check_source_names(root, entry, registry["generic_env"])


def _check_source_names(root: Path, entry: dict[str, Any], generic_env: list[str]) -> list[Finding]:
    tools, envs = scan_names(root)
    generic = set(generic_env)
    findings: list[Finding] = []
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
        "---",
        "title: Namespace registry",
        "summary: Published MCP and environment prefixes",
        "section: Reference",
        "---",
        "",
        "<!-- Generated by `repo-standard namespaces`. Do not edit. -->",
        "# Namespace registry",
        "",
        "The bundled registry contains public allocations and an example. To add private"
        " allocations, use the `namespaces` setting in `.repo-standard.toml`,"
        " `REPO_STANDARD_NAMESPACES`, or `--registry FILE`. When no overlay is configured,"
        " repositories without an entry are checked against their declared prefixes.",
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
            f"`{e['env_prefix']}`" if e.get("env_prefix") else "-",
            e.get("status", "-"),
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
        "Submit public allocation changes to agent-repo-template. Store private overlays"
        " and any Markdown generated from them in a private repository.",
        "",
    ]
    return "\n".join(lines)
