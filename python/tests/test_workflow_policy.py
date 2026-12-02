"""S03: workflow policy. Aggregates are stable, refs are pinned, no unsafe triggers."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from repo_standard import review

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted(
    [
        *(ROOT / ".github/workflows").glob("*.yml"),
        *(ROOT / "template/.github/workflows").glob("*.jinja"),
    ]
)
SHA = re.compile(r"@[0-9a-f]{40}( |$)|@@\{ standard_sha \}@")


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_remote_ref_is_pinned_by_full_sha(path: Path) -> None:
    for ref in re.findall(r"^\s*(?:-\s*)?uses:\s*(\S+.*)$", path.read_text(), re.M):
        if ref.startswith("./"):
            continue
        assert SHA.search(ref), f"{path.name}: {ref}"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_no_unsafe_triggers_and_least_privilege(path: Path) -> None:
    text = path.read_text()
    assert "pull_request_target" not in text
    assert "continue-on-error" not in text
    assert re.search(r"^permissions:\n\s+contents: read", text, re.M)
    assert "timeout-minutes" in text


def test_reusable_workflows_use_workflow_call() -> None:
    for path in (ROOT / ".github/workflows").glob("reusable-*.yml"):
        assert "workflow_call:" in path.read_text(), path.name


def test_caller_exposes_stable_aggregate_names() -> None:
    text = (ROOT / "template/.github/workflows/ci.yml.jinja").read_text()
    assert "name: quality / gate" in text
    assert "if: always()" in text
    assert re.search(r"^  standard:\n", text, re.M)
    assert re.search(r"^  review:\n", text, re.M)
    assert (ROOT / ".github/workflows/reusable-review.yml").read_text().count("name: gate") == 1
    assert "name: conformance" in (ROOT / ".github/workflows/reusable-conformance.yml").read_text()


def test_public_fork_workflows_use_no_secrets() -> None:
    for path in WORKFLOWS:
        assert "secrets." not in path.read_text(), path.name


def test_author_checkbox_cannot_satisfy_review_gate() -> None:
    head = "e" * 40
    body_only = [{"user": {"login": "author"}, "body": f"- [x] reviewed review-attested: {head}"}]
    assert not review.evaluate([], body_only, {"owner"}, head)[0]
