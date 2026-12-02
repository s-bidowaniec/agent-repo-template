"""STD-080: review gates for GitHub and Forgejo pull requests."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ATTEST = re.compile(r"^review-attested:\s*([0-9a-f]{40})\s*$", re.M)
OWNER = re.compile(r"@([A-Za-z0-9-]+)")
FENCED_BLOCK = re.compile(
    r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[\x60~]*[ \t]*$|\Z)", re.M | re.S
)
RECORD_HEADING = re.compile(r"^ {0,3}##[ \t]+Review record[ \t]*$", re.M)
SECTION_HEADING = re.compile(r"^ {0,3}#{1,2}[ \t]+", re.M)
RECORD_FIELD = re.compile(
    r"^ {0,3}(?:[-+*][ \t]+)?(Implementing model|Reviewing model|Reviewed head SHA):([^\n]*)$",
    re.M,
)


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


def evaluate_forgejo(body: str, head_sha: str) -> tuple[bool, str]:
    """Validate the PR description's review record against the current head SHA."""
    markdown = FENCED_BLOCK.sub("", "\n".join(body.splitlines()))
    headings = list(RECORD_HEADING.finditer(markdown))
    if len(headings) != 1:
        return False, "expected exactly one '## Review record' section"
    section = SECTION_HEADING.split(markdown[headings[0].end() :], maxsplit=1)[0]
    fields = RECORD_FIELD.findall(section)
    record = {key: value.strip() for key, value in fields}
    if len(fields) != len(record) or not all(record.values()):
        return False, "review record fields must be unique and nonempty"
    author = record.get("Implementing model", "").casefold()
    reviewer = record.get("Reviewing model", "").casefold()
    if not author or reviewer in ("", "pending"):
        return False, "review record must name both models and a completed review"
    if reviewer == author:
        return False, "reviewing model must differ from implementing model"
    if not re.fullmatch(r"[a-f0-9]{40}", head_sha) or record.get("Reviewed head SHA") != head_sha:
        return False, "reviewed head SHA must equal the current PR head SHA"
    return True, "review record is complete for the current PR head SHA"


def run_forgejo_review(repo: str, pr: int, event_head: str) -> tuple[int, str]:
    """Fetch the current PR description and head from the Forgejo API."""
    api_url = os.environ.get("GITHUB_API_URL", "").rstrip("/")
    if not api_url:
        api_url = os.environ.get("GITHUB_SERVER_URL", "").rstrip("/") + "/api/v1"
    job_token = os.environ.get("GITHUB_TOKEN")
    try:
        if not job_token or urlsplit(api_url).scheme not in ("https", "http"):
            return 5, "Forgejo API URL and job token are required"
        request = Request(f"{api_url}/repos/{repo}/pulls/{pr}")  # noqa: S310 - URL scheme checked
        request.add_unredirected_header("Authorization", f"token {job_token}")
        with urlopen(request, timeout=30) as response:  # noqa: S310 - URL scheme checked above
            metadata = json.load(response)
        head_sha = metadata["head"]["sha"]
        body = metadata["body"]
    except (OSError, ValueError, KeyError, TypeError):
        return 5, "could not read Forgejo PR metadata"
    if head_sha != event_head:
        return 4, "PR head changed since this workflow was triggered"
    if body is not None and not isinstance(body, str):
        return 5, "Forgejo PR description is invalid"
    ok, message = evaluate_forgejo(body or "", event_head)
    return (0 if ok else 4), message
