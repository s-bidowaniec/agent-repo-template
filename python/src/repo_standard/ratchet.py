"""Legacy baseline ratchet: block new findings, never count-based; no silent expansion."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from repo_standard.findings import UNWAIVABLE, Finding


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


def baseline_at(root: Path, rel: str, ref: str) -> set[str] | None:
    """Return baseline fingerprints at ``ref``: empty when the file is absent there, None on lookup failure."""
    resolved = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if resolved.returncode != 0:
        return None
    exists = subprocess.run(
        ["git", "cat-file", "-e", f"{ref}:{rel}"], cwd=root, capture_output=True, check=False
    )
    if exists.returncode != 0:
        return set()
    run = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=root, capture_output=True, check=False
    )
    try:
        return {str(f["fingerprint"]) for f in json.loads(run.stdout).get("findings", [])}
    except (ValueError, KeyError, TypeError):
        return None


def check_expansion(root: Path, rel: str, merge_base: str | None) -> list[Finding]:
    """Report baseline entries not present at the merge base; fail closed when the base is unreadable."""
    if not merge_base:
        return []
    before = baseline_at(root, rel, merge_base)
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
