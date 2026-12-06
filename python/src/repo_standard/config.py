"""Load ``.repo-standard.toml`` and the answers file."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROFILES = ("python", "rust", "mixed", "assets")
CAPABILITIES = ("mcp", "native", "qgis", "windows")
FORGES = ("github", "forgejo")
DEFAULT_FORGE = "github"
REVIEW_POLICIES = ("model-record", "owner-approval")
DEFAULT_REVIEW_POLICY = "model-record"
VERSION_PATTERN = r"[0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+)?"
AGENTS_VERSION = re.compile(rf"(?<=repo-standard/)({VERSION_PATTERN})(?!\w|\.\w)")


class ConfigError(ValueError):
    """Raised when the repository configuration is missing or malformed."""


@dataclass(frozen=True)
class RepoConfig:
    """Parsed repository standard configuration."""

    standard_version: str
    profile: str
    capabilities: tuple[str, ...]
    python_floor: str
    python_layout: str
    visibility: str
    license_profile: str
    env_prefix: str
    mcp_prefix: str
    agents_max_lines: int
    baseline_path: str
    exceptions_path: str
    raw: dict[str, Any] = field(default_factory=dict)
    forge: str = DEFAULT_FORGE
    review_policy: str = DEFAULT_REVIEW_POLICY
    namespaces: str | None = None
    required_checks: tuple[str, ...] = ()

    @property
    def has_rust(self) -> bool:
        """Return True when the profile declares Rust."""
        return self.profile in ("rust", "mixed")

    @property
    def generated_aggregates(self) -> bool:
        """Return whether the repository uses per-change aggregate inputs."""
        return self.raw.get("aggregates", {}).get("generated", False) is True


def _required_checks(checks: object) -> tuple[str, ...]:
    if not isinstance(checks, dict):
        raise ConfigError("checks must be a table")
    required = checks.get("required", [])
    if not isinstance(required, list) or any(
        not isinstance(name, str) or not re.fullmatch(r"local-[a-z][a-z0-9-]*", name)
        for name in required
    ):
        raise ConfigError("checks.required must be a list of local-* recipe names")
    if len(set(required)) != len(required):
        raise ConfigError("checks.required contains duplicate recipe names")
    return tuple(required)


def _capabilities(value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(cap, str) for cap in value):
        raise ConfigError("capabilities in .repo-standard.toml must be a list of strings")
    unknown = [cap for cap in value if cap not in CAPABILITIES]
    if unknown:
        raise ConfigError(f"unknown capabilities: {unknown}")
    return tuple(value)


def load_config(root: Path) -> RepoConfig:
    """Read and validate ``.repo-standard.toml`` under ``root``."""
    path = root / ".repo-standard.toml"
    if not path.is_file():
        msg = ".repo-standard.toml is missing"
        raise ConfigError(msg)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        msg = f".repo-standard.toml is not valid TOML: {exc}"
        raise ConfigError(msg) from exc
    if data.get("schema_version") != "repo-standard-config/1":
        msg = "unsupported schema_version in .repo-standard.toml"
        raise ConfigError(msg)
    profile = str(data.get("profile", ""))
    if profile not in PROFILES:
        msg = f"profile must be one of {PROFILES}"
        raise ConfigError(msg)
    forge = data.get("forge", DEFAULT_FORGE)
    if forge not in FORGES:
        msg = f"forge must be one of {FORGES}"
        raise ConfigError(msg)
    review_policy = data.get("review_policy", DEFAULT_REVIEW_POLICY)
    if review_policy not in REVIEW_POLICIES:
        msg = f"review_policy must be one of {REVIEW_POLICIES}"
        raise ConfigError(msg)
    caps = _capabilities(data.get("capabilities", []))
    mcp_prefix = data.get("mcp_prefix", "")
    if not isinstance(mcp_prefix, str):
        raise ConfigError("mcp_prefix in .repo-standard.toml must be a string")
    checks = data.get("checks", {})
    required_checks = _required_checks(checks)
    aggregates = data.get("aggregates", {})
    if not isinstance(aggregates, dict) or not isinstance(aggregates.get("generated", False), bool):
        raise ConfigError("aggregates.generated must be a boolean in the [aggregates] table")
    namespaces = data.get("namespaces")
    if namespaces is not None and (not isinstance(namespaces, str) or not namespaces.strip()):
        raise ConfigError("namespaces must be a non-empty path string")
    return RepoConfig(
        standard_version=str(data.get("standard_version", "")),
        profile=profile,
        capabilities=caps,
        python_floor=str(data.get("python_floor", "3.12")),
        python_layout=str(data.get("python_layout", "python/src")),
        visibility=str(data.get("visibility", "private")),
        license_profile=str(data.get("license_profile", "")),
        env_prefix=str(data.get("env_prefix", "")),
        mcp_prefix=mcp_prefix,
        agents_max_lines=int(data.get("agents_max_lines", 120)),
        baseline_path=str(checks.get("legacy_baseline", ".standard/baseline.json")),
        exceptions_path=str(checks.get("exceptions", ".standard/exceptions.toml")),
        raw=data,
        forge=forge,
        review_policy=review_policy,
        namespaces=namespaces,
        required_checks=required_checks,
    )


def load_answers(root: Path) -> dict[str, Any]:
    """Read ``.copier-answers.yml`` (empty mapping when absent)."""
    path = root / ".copier-answers.yml"
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}
