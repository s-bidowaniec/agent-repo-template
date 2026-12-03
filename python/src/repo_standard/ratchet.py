"""Legacy baseline ratchet: block new findings, never count-based; no silent expansion."""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from repo_standard.config import ConfigError, RepoConfig
from repo_standard.findings import UNWAIVABLE, Finding

PYTHON_RULES = {"ruff": "STD-020.ruff", "mypy": "STD-020.mypy"}


@dataclass(frozen=True)
class BaselineChange:
    """Protected fingerprints and the candidate entries awaiting quality validation."""

    ancestor: str | None
    protected: set[str] | Literal["unadopted"] | None
    initialization: dict[str, set[str]] | None = None
    findings: list[Finding] = field(default_factory=list)


def _commit_at(root: Path, ref: str) -> str | None:
    commit = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    return commit.stdout.decode("ascii").strip() if commit.returncode == 0 else None


def _merge_base(root: Path, commit: str) -> str | None:
    result = subprocess.run(
        ["git", "merge-base", "HEAD", commit],
        cwd=root,
        capture_output=True,
        check=False,
    )
    return result.stdout.decode("ascii").strip() if result.returncode == 0 else None


def _read_baseline(root: Path, rel: str) -> dict[str, Any]:
    path = root / rel
    if not path.is_file():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _fingerprints(data: dict[str, Any]) -> set[str]:
    return {str(f["fingerprint"]) for f in data.get("findings", [])}


def load_baseline(root: Path, rel: str) -> set[str]:
    """Return fingerprints recorded in the baseline file (empty when absent)."""
    return _fingerprints(_read_baseline(root, rel))


def apply_baseline(findings: list[Finding], baseline: set[str]) -> tuple[list[Finding], int]:
    """Split findings into new ones and a count of baselined ones (never for unwaivable families)."""
    new: list[Finding] = []
    suppressed = 0
    for finding in findings:
        if finding.fingerprint in baseline and finding.family not in UNWAIVABLE:
            suppressed += 1
        else:
            new.append(finding)
    return new, suppressed


def _baseline_at(root: Path, rel: str, ref: str) -> dict[str, Any] | Literal["unadopted"] | None:
    tree = subprocess.run(
        [
            "git",
            "--literal-pathspecs",
            "ls-tree",
            "--name-only",
            "-z",
            f"{ref}^{{commit}}",
            "--",
            ".copier-answers.yml",
            rel,
        ],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if tree.returncode != 0:
        return None
    paths = tree.stdout.split(b"\0")
    if b".copier-answers.yml" not in paths:
        return "unadopted"
    if rel.encode() not in paths:
        return {}
    try:
        data: dict[str, Any] = json.loads(_content_at(root, ref, rel))
        _fingerprints(data)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return data


def _content_at(root: Path, ref: str, rel: str) -> str:
    run = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=root, capture_output=True, check=False
    )
    if run.returncode != 0:
        raise ConfigError(f"cannot read {rel} at the merge base")
    return run.stdout.decode("utf-8")


def _expansion(
    rel: str, before: set[str] | Literal["unadopted"] | None, after: set[str]
) -> list[Finding]:
    if before == "unadopted":
        return []
    if before is None:
        return [
            Finding(
                "STD-020.baseline-lookup",
                rel,
                "cannot read the baseline at the merge base; refusing to compare",
                detail="lookup",
            )
        ]
    added = after - before
    if added:
        return [
            Finding(
                "STD-020.baseline-expanded",
                rel,
                f"{len(added)} baseline entries added since the merge base; needs a migration ADR and independent review",
                detail=",".join(sorted(added)),
            )
        ]
    return []


def _initial_entries(data: dict[str, Any]) -> dict[str, set[str]]:
    entries: dict[str, set[str]] = {tool: set() for tool in PYTHON_RULES}
    tools = {rule: tool for tool, rule in PYTHON_RULES.items()}
    seen: set[str] = set()
    rows = data.get("findings", [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ConfigError("baseline initialization requires a list of findings")
    for row in rows:
        tool = tools.get(row.get("rule"))
        fingerprint = row.get("fingerprint")
        if (
            tool is None
            or not isinstance(fingerprint, str)
            or not re.fullmatch(r"[a-f0-9]{16}", fingerprint)
            or fingerprint in seen
        ):
            raise ConfigError("baseline initialization requires unique Ruff and mypy fingerprints")
        entries[tool].add(fingerprint)
        seen.add(fingerprint)
    return entries


def _check_initial_settings(root: Path, ancestor: str) -> None:
    paths = ["pyproject.toml", "ruff.toml", ".ruff.toml", ".standard/ruff.toml"]
    patterns = [f":(glob)**/{path}" for path in paths[:3]]
    diff = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", "-z", ancestor, "--", *patterns, paths[3]],
        cwd=root,
        capture_output=True,
        check=True,
    )
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z", "--", *patterns, paths[3]],
        cwd=root,
        capture_output=True,
        check=True,
    )
    for rel in set((diff.stdout + untracked.stdout).decode("utf-8").split("\0")) - {""}:
        path = root / rel
        if path.name != "pyproject.toml" or not path.is_file():
            raise ConfigError("baseline initialization must preserve Ruff and mypy settings")
        before = tomllib.loads(_content_at(root, ancestor, rel)).get("tool", {})
        after = tomllib.loads(path.read_text(encoding="utf-8")).get("tool", {})
        if any(before.get(tool) != after.get(tool) for tool in PYTHON_RULES):
            raise ConfigError("baseline initialization must preserve Ruff and mypy settings")


def _check_activation(
    root: Path, cfg: RepoConfig, ancestor: str, before: dict[str, Any], after: dict[str, Any]
) -> dict[str, set[str]] | None:
    base = tomllib.loads(_content_at(root, ancestor, ".repo-standard.toml"))
    if base.get("schema_version") != "repo-standard-config/1":
        raise ConfigError("unknown standard configuration at the merge base")
    base_checks = base.get("checks", {})
    was_enabled = base_checks.get("python_ratchet", False)
    enabled = cfg.raw.get("checks", {}).get("python_ratchet", False)
    if not isinstance(was_enabled, bool) or not isinstance(enabled, bool):
        raise ConfigError("invalid Python ratchet setting")
    if not enabled and was_enabled:
        raise ConfigError("the Python ratchet must stay enabled")
    if not enabled:
        return None
    base_path = base_checks.get("legacy_baseline", ".standard/baseline.json")
    if cfg.baseline_path != base_path:
        raise ConfigError("the Python ratchet baseline path must match the merge base")
    if was_enabled or before.get("findings", []) != [] or before.get("tools", {}) != {}:
        return None
    if cfg.python_layout != base.get("python_layout", "python/src"):
        raise ConfigError("baseline initialization must preserve the Python source layout")
    _check_initial_settings(root, ancestor)
    return _initial_entries(after)


def compare_baseline(
    root: Path, rel: str, ref: str, *, cfg: RepoConfig | None = None
) -> BaselineChange:
    """Classify a comparison against the protected Git merge base."""
    commit = _commit_at(root, ref)
    ancestor = _merge_base(root, commit) if commit is not None else None
    data = _baseline_at(root, rel, ancestor) if ancestor is not None else None
    after = _read_baseline(root, rel)
    if not isinstance(data, dict):
        return BaselineChange(ancestor, data, findings=_expansion(rel, data, _fingerprints(after)))
    protected = _fingerprints(data)
    if cfg is not None and ancestor is not None:
        try:
            if (entries := _check_activation(root, cfg, ancestor, data, after)) is not None:
                if ancestor != commit:
                    raise ConfigError("baseline initialization requires an up-to-date PR branch")
                return BaselineChange(ancestor, protected, initialization=entries)
        except (ValueError, AttributeError, TypeError, subprocess.CalledProcessError) as exc:
            text = str(exc) if isinstance(exc, ConfigError) else "invalid merge-base ratchet state"
            return BaselineChange(
                ancestor, protected, findings=[Finding("STD-020.baseline-init-invalid", rel, text)]
            )
    return BaselineChange(
        ancestor, protected, findings=_expansion(rel, protected, _fingerprints(after))
    )


def check_expansion(root: Path, rel: str, merge_base: str | None) -> list[Finding]:
    """Check a baseline comparison without allowing Python initialization."""
    if not merge_base:
        return []
    return compare_baseline(root, rel, merge_base).findings
