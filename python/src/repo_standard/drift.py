"""STD-001: managed-file drift against a fresh render of the bundled (pinned) template."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import tempfile
import tomllib
from pathlib import Path
from typing import Any

from copier import run_copy

from repo_standard import __version__
from repo_standard.config import DEFAULT_REVIEW_POLICY, RepoConfig, load_answers
from repo_standard.docs import standard_data
from repo_standard.findings import Finding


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
    findings: list[Finding] = []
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
    """Check that the forge, review policy, version and source pin match the Copier answers."""
    findings: list[Finding] = []
    if answers and cfg.forge != answers.get("forge", "github"):
        findings.append(
            Finding(
                "STD-001.forge-mismatch",
                ".repo-standard.toml",
                "forge differs from .copier-answers.yml",
                detail="forge",
            )
        )
    if answers and cfg.review_policy != answers.get("review_policy", DEFAULT_REVIEW_POLICY):
        findings.append(
            Finding(
                "STD-001.review-policy-mismatch",
                ".repo-standard.toml",
                "review_policy differs from .copier-answers.yml",
                detail="review_policy",
            )
        )
    if answers and cfg.standard_version != str(answers.get("standard_version", "")):
        findings.append(
            Finding(
                "STD-001.version-mismatch",
                ".repo-standard.toml",
                "standard_version differs from .copier-answers.yml",
                detail="version",
            )
        )
    sha = str(answers.get("standard_sha", ""))
    pyproject = root / "pyproject.toml"
    if (
        sha
        and pyproject.is_file()
        and "agent-repo-template" in pyproject.read_text(encoding="utf-8")
        and sha not in pyproject.read_text(encoding="utf-8")
    ):
        findings.append(
            Finding(
                "STD-001.pin-mismatch",
                "pyproject.toml",
                "repo-standard source rev differs from standard_sha",
                detail="rev",
            )
        )
    return findings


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
