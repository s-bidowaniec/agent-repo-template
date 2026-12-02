"""STD-080: review gate. A maintainer approval or attestation of the exact head SHA is required."""

from __future__ import annotations

import base64
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

ATTEST = re.compile(r"^review-attested:\s*([0-9a-f]{40})\s*$", re.M)
OWNER = re.compile(r"@([A-Za-z0-9-]+)")


def codeowners(path: Path) -> set[str]:
    """Return GitHub logins named in a CODEOWNERS file."""
    if not path.is_file():
        return set()
    return {
        m.lower()
        for line in path.read_text(encoding="utf-8").splitlines()
        if not line.startswith("#")
        for m in OWNER.findall(line)
    }


def _gh(args: list[str]) -> list[dict[str, Any]]:
    run = subprocess.run(
        ["gh", "api", "--paginate", *args], capture_output=True, text=True, check=True
    )
    text = run.stdout.strip()
    if not text:
        return []
    # --paginate may concatenate JSON arrays: normalize.
    return [item for chunk in re.split(r"(?<=\])\s*(?=\[)", text) for item in json.loads(chunk)]


DECISIVE = ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")


def latest_decisions(reviews: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """Return each reviewer's latest decisive review (later reviews replace earlier ones)."""
    latest: dict[str, Mapping[str, Any]] = {}
    for review in reviews:
        if review.get("state") not in DECISIVE:
            continue
        user = str((review.get("user") or {}).get("login", "")).lower()
        latest[user] = review
    return latest


def evaluate(
    reviews: Sequence[Mapping[str, Any]],
    comments: Sequence[Mapping[str, Any]],
    owners: set[str],
    head_sha: str,
) -> tuple[bool, str]:
    """Decide the review gate from API payloads (pure function; tested with fixtures)."""
    decisions = latest_decisions(reviews)
    for user, review in decisions.items():
        if user in owners and review.get("state") == "CHANGES_REQUESTED":
            return False, "a maintainer's latest review requests changes"
    for user, review in decisions.items():
        if (
            user in owners
            and review.get("state") == "APPROVED"
            and review.get("commit_id") == head_sha
        ):
            return True, "approved by a maintainer on the head SHA"
    for comment in comments:
        user = str((comment.get("user") or {}).get("login", "")).lower()
        match = ATTEST.search(str(comment.get("body", "")))
        if user in owners and match and match.group(1) == head_sha:
            return True, "maintainer attestation of the head SHA"
    return False, "no maintainer approval or attestation for the current head SHA"


def owners_from_base(repo: str, base_sha: str) -> set[str]:
    """Read CODEOWNERS at the protected base commit, never from the proposed change."""
    for location in (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"):
        run = subprocess.run(
            ["gh", "api", f"repos/{repo}/contents/{location}?ref={base_sha}", "-q", ".content"],
            capture_output=True,
            text=True,
            check=False,
        )
        if run.returncode == 0 and run.stdout.strip():
            text = base64.b64decode(run.stdout).decode("utf-8", "replace")
            return {
                m.lower()
                for line in text.splitlines()
                if not line.startswith("#")
                for m in OWNER.findall(line)
            }
    return set()


def run_review(repo: str, pr: int, head_sha: str, base_sha: str, bootstrap: set[str]) -> int:
    """Return 0 when the gate passes, 4 when it refuses, 5 when the check cannot run."""
    try:
        owners = owners_from_base(repo, base_sha) or bootstrap
        if not owners:
            return 5
        reviews = _gh([f"repos/{repo}/pulls/{pr}/reviews"])
        comments = _gh([f"repos/{repo}/issues/{pr}/comments"])
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
        return 5
    ok, _ = evaluate(reviews, comments, owners, head_sha)
    return 0 if ok else 4
