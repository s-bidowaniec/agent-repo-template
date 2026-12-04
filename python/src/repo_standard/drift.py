"""STD-001: managed-file drift against a fresh render of the bundled (pinned) template."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from copier import run_copy

from repo_standard import __version__
from repo_standard.config import (
    AGENTS_VERSION,
    DEFAULT_FORGE,
    DEFAULT_REVIEW_POLICY,
    VERSION_PATTERN,
    ConfigError,
    RepoConfig,
    load_answers,
)
from repo_standard.contract_checks import ContractViolation, read_schema
from repo_standard.docs import standard_data
from repo_standard.findings import Finding
from repo_standard.paths import confined_path


def render_reference(root: Path, dest: Path) -> None:
    """Render the bundled template into ``dest`` using the answers recorded in ``root``."""
    answers = {k: v for k, v in load_answers(root).items() if not k.startswith("_")}
    run_copy(
        str(standard_data()),
        dest,
        data=answers,
        defaults=True,
        overwrite=True,
        quiet=True,
        unsafe=False,
    )


def exact_patterns() -> list[str]:
    """Return the manifest globs of exact-mode files."""
    path = standard_data() / "standard" / "manifest.toml"
    return [str(p) for p in tomllib.loads(path.read_text(encoding="utf-8"))["exact"]]


def _owned_paths(answers: dict[str, Any]) -> set[str]:
    path = standard_data() / "standard/manifest.toml"
    allowed = set(tomllib.loads(path.read_text(encoding="utf-8"))["ownable"])
    owned = answers.get("repo_owned_files", [])
    if (
        not isinstance(owned, list)
        or any(not isinstance(item, str) or item not in allowed for item in owned)
        or len(owned) != len(set(owned))
    ):
        raise ConfigError(
            "repo_owned_files must list unique paths eligible for repository ownership"
        )
    return set(owned)


def _ownership_findings(root: Path, owned: set[str]) -> list[Finding]:
    findings: list[Finding] = []
    for rel in sorted(owned):
        try:
            path = confined_path(root, rel)
            if rel.endswith(".schema.json"):
                read_schema(root, rel)
            elif not path.read_text(encoding="utf-8").strip():
                findings.append(
                    Finding("STD-010.owned-policy", rel, "owned policy document is empty")
                )
        except (ConfigError, ContractViolation, OSError, UnicodeError) as exc:
            findings.append(Finding("STD-010.owned-file", rel, str(exc)))
    return findings


def is_exact(rel: str, patterns: list[str]) -> bool:
    """Return True when ``rel`` is an exact-mode managed file."""
    return any(fnmatch.fnmatch(rel, p) for p in patterns)


def digest(path: Path) -> str:
    """Return the SHA-256 hex digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rendered_exact_files(reference: Path) -> dict[str, Path]:
    """Map repo-relative paths to rendered exact files."""
    patterns = exact_patterns()
    return {
        p.relative_to(reference).as_posix(): p
        for p in sorted(reference.rglob("*"))
        if p.is_file() and is_exact(p.relative_to(reference).as_posix(), patterns)
    }


def check_drift(root: Path) -> list[Finding]:
    """Compare exact-mode files in ``root`` with a fresh render; trust nothing in the lock file."""
    if not (root / ".copier-answers.yml").is_file():
        return [
            Finding(
                "STD-001.no-answers",
                ".copier-answers.yml",
                "missing; the repository was not created or adopted through Copier",
            )
        ]
    try:
        owned = _owned_paths(load_answers(root))
    except ConfigError as exc:
        return [Finding("STD-001.ownership", ".copier-answers.yml", str(exc))]
    findings = _ownership_findings(root, owned)
    with tempfile.TemporaryDirectory() as tmp:
        reference = Path(tmp)
        try:
            render_reference(root, reference)
        except Exception as exc:  # noqa: BLE001 - report as a checker incompleteness, not as drift
            return [
                Finding(
                    "STD-001.render-failed",
                    ".copier-answers.yml",
                    f"cannot render the pinned template: {type(exc).__name__}",
                )
            ]
        for rel, ref_file in rendered_exact_files(reference).items():
            if rel in owned:
                continue
            target = root / rel
            if not target.is_file():
                findings.append(
                    Finding("STD-001.managed-missing", rel, "managed file is missing", detail=rel)
                )
            elif digest(target) != digest(ref_file):
                findings.append(
                    Finding(
                        "STD-001.drift",
                        rel,
                        "managed file differs from the pinned template",
                        detail=rel,
                    )
                )
    return findings


def check_version_sync(root: Path, cfg: RepoConfig, answers: dict[str, Any]) -> list[Finding]:
    """Check that repository settings, version and source pins match the answers."""
    if not answers:
        return []
    wanted = str(answers.get("standard_version", ""))
    findings: list[Finding] = []
    fields = (
        ("profile", "profile", cfg.profile, answers.get("profile", cfg.profile)),
        (
            "capabilities",
            "capabilities",
            sorted(cfg.capabilities),
            sorted(answers.get("capabilities", cfg.capabilities)),
        ),
        ("mcp-prefix", "mcp_prefix", cfg.mcp_prefix, answers.get("mcp_prefix", cfg.mcp_prefix)),
        ("forge", "forge", cfg.forge, answers.get("forge", DEFAULT_FORGE)),
        (
            "review-policy",
            "review_policy",
            cfg.review_policy,
            answers.get("review_policy", DEFAULT_REVIEW_POLICY),
        ),
        ("version", "standard_version", cfg.standard_version, wanted),
    )
    for rule, field, actual, expected in fields:
        if actual != expected:
            findings.append(
                _stale_pin(rule, ".repo-standard.toml", f"{field} differs from .copier-answers.yml")
            )
    tag = str(answers.get("_commit", ""))
    if re.fullmatch(rf"v{VERSION_PATTERN}", tag) and tag != f"v{wanted}":
        findings.append(
            _stale_pin(
                "release", ".copier-answers.yml", "Copier release tag differs from standard_version"
            )
        )
    agents = root / "AGENTS.md"
    if (
        wanted
        and agents.is_file()
        and any(pin != wanted for pin in AGENTS_VERSION.findall(agents.read_text(encoding="utf-8")))
    ):
        findings.append(
            _stale_pin(
                "agents-version", "AGENTS.md", "repo-standard version differs from the answers"
            )
        )
    return findings + _check_uv_pins(root, str(answers.get("standard_sha", "")))


def _stale_pin(rule: str, path: str, message: str) -> Finding:
    details = {"mcp-prefix": "mcp_prefix", "review-policy": "review_policy", "pin": "rev"}
    return Finding(
        f"STD-001.{rule}-mismatch",
        path,
        f"{message}. Use `just standard-update VERSION`.",
        detail=details.get(rule, rule),
    )


def _check_uv_pins(root: Path, sha: str) -> list[Finding]:
    pyproject = root / "pyproject.toml"
    if not sha or not pyproject.is_file():
        return []
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    source = data.get("tool", {}).get("uv", {}).get("sources", {}).get("repo-standard")
    if not isinstance(source, dict) or "git" not in source:
        return []
    findings = []
    if source.get("rev") != sha:
        findings.append(
            _stale_pin(
                "pin", "pyproject.toml", "repo-standard source rev differs from standard_sha"
            )
        )
    lock = root / "uv.lock"
    if lock.is_file() and not _lock_matches(lock, sha):
        findings.append(
            _stale_pin(
                "lock-pin", "uv.lock", "locked repo-standard revision differs from standard_sha"
            )
        )
    return findings


def _lock_matches(lock: Path, sha: str) -> bool:
    try:
        packages = tomllib.loads(lock.read_text(encoding="utf-8")).get("package", [])
        sources = [
            urlsplit(package.get("source", {}).get("git", ""))
            for package in packages
            if package.get("name") == "repo-standard"
        ]
    except (ValueError, AttributeError):
        return False
    return bool(sources) and all(
        url.fragment == sha and parse_qs(url.query).get("rev") == [sha] for url in sources
    )


def build_lock(root: Path, answers: dict[str, Any]) -> dict[str, Any]:
    """Return the content of ``.standard/lock.json`` (informational; drift never trusts it)."""
    with tempfile.TemporaryDirectory() as tmp:
        reference = Path(tmp)
        render_reference(root, reference)
        digests = {rel: digest(p) for rel, p in rendered_exact_files(reference).items()}
    return {
        "schema_version": "repo-standard-lock/1",
        "standard_version": answers.get("standard_version"),
        "standard_sha": answers.get("standard_sha"),
        "checker_version": __version__,
        "rendered_exact_digests": digests,
    }


def write_lock(root: Path) -> Path:
    """Write ``.standard/lock.json`` and return its path."""
    path = root / ".standard" / "lock.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    answers = load_answers(root)
    path.write_text(
        json.dumps(build_lock(root, answers), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path
