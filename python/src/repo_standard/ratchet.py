"""Legacy baseline ratchet: block new findings, never count-based; no silent expansion."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Literal

from repo_standard.findings import UNWAIVABLE, Finding


def merge_base_of(root: Path, ref: str) -> str | None:
    """Resolve the actual common ancestor of HEAD and the supplied base ref."""
    commit = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if commit.returncode:
        return None
    result = subprocess.run(
        ["git", "merge-base", "HEAD", commit.stdout.decode("ascii").strip()],
        cwd=root,
        capture_output=True,
        check=False,
    )
    return result.stdout.decode("ascii").strip() if result.returncode == 0 else None


def load_baseline(root: Path, rel: str) -> set[str]:
    """Return fingerprints recorded in the baseline file (empty when absent)."""
    path = root / rel
    if not path.is_file():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(f["fingerprint"]) for f in data.get("findings", [])}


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


def baseline_at(root: Path, rel: str, ref: str) -> set[str] | Literal["unadopted"] | None:
    """Return fingerprints, an unadopted base marker, or None on lookup failure."""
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
        return set()
    run = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=root, capture_output=True, check=False
    )
    if run.returncode != 0:
        return None
    try:
        return {str(f["fingerprint"]) for f in json.loads(run.stdout).get("findings", [])}
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def check_expansion(root: Path, rel: str, merge_base: str | None) -> list[Finding]:
    """Report baseline entries not present at the merge base; fail closed when the base is unreadable."""
    if not merge_base:
        return []
    ancestor = merge_base_of(root, merge_base)
    before = baseline_at(root, rel, ancestor) if ancestor is not None else None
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
    added = load_baseline(root, rel) - before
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
