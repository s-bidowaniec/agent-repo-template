"""STD-080: review gate. A maintainer approval or attestation of the exact head SHA is required."""

from __future__ import annotations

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


def evaluate(
    reviews: Sequence[Mapping[str, Any]],
    comments: Sequence[Mapping[str, Any]],
    owners: set[str],
    head_sha: str,
) -> tuple[bool, str]:
    """Decide the review gate from API payloads (pure function; tested with fixtures)."""
    for review in reviews:
        user = str((review.get("user") or {}).get("login", "")).lower()
        if (
            review.get("state") == "APPROVED"
            and user in owners
            and review.get("commit_id") == head_sha
        ):
            return True, "approved by a maintainer on the head SHA"
    for comment in comments:
        user = str((comment.get("user") or {}).get("login", "")).lower()
        match = ATTEST.search(str(comment.get("body", "")))
        if user in owners and match and match.group(1) == head_sha:
            return True, "maintainer attestation of the head SHA"
    return False, "no maintainer approval or attestation for the current head SHA"


def run_review(repo: str, pr: int, head_sha: str, owners_file: Path) -> int:
    """Return 0 when the gate passes, 4 when it refuses, 5 when the check cannot run."""
    owners = codeowners(owners_file)
    if not owners:
        return 5
    try:
        reviews = _gh([f"repos/{repo}/pulls/{pr}/reviews"])
        comments = _gh([f"repos/{repo}/issues/{pr}/comments"])
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
        return 5
    ok, _ = evaluate(reviews, comments, owners, head_sha)
    return 0 if ok else 4
