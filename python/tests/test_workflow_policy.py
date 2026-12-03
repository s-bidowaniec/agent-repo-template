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
    assert (
        "timeout-minutes" in text or "runs-on" not in text
    )  # call-only files delegate to the callee


def test_reusable_workflows_use_workflow_call() -> None:
    for path in (ROOT / ".github/workflows").glob("reusable-*.yml"):
        assert "workflow_call:" in path.read_text(), path.name


def test_workflow_selectors_are_passed_as_arguments() -> None:
    python_workflow = (ROOT / ".github/workflows/reusable-python.yml").read_text()
    stage_workflow = (ROOT / ".github/workflows/reusable-stage.yml").read_text()
    assert 'repo-standard task contract-path -- "$TEST_PATH"' in python_workflow
    assert "TEST_PATH: ${{ inputs.test-path }}" in python_workflow
    assert python_workflow.index("task contract-path") < python_workflow.index("task test-tiers")
    assert 'repo-standard task stage-contract -- "$SELECTION"' in stage_workflow
    assert "SELECTION: ${{ inputs.selection }}" in stage_workflow


def test_caller_exposes_stable_aggregate_names() -> None:
    text = (ROOT / "template/.github/workflows/ci.yml.jinja").read_text()
    assert "name: quality / gate" in text
    assert "if: always()" in text
    standard = (ROOT / "template/.github/workflows/standard.yml.jinja").read_text()
    assert re.search(r"^  standard:\n", standard, re.M)
    assert not re.search(r"^  review:\n", text, re.M)  # the review gate lives in review.yml
    review = (ROOT / "template/.github/workflows/review.yml.jinja").read_text()
    assert "pull_request_review:" in review
    assert re.search(r"^  review:\n", review, re.M)
    assert (ROOT / ".github/workflows/reusable-review.yml").read_text().count("name: gate") == 1
    assert "name: conformance" in (ROOT / ".github/workflows/reusable-conformance.yml").read_text()


def test_public_fork_workflows_use_no_secrets() -> None:
    for path in WORKFLOWS:
        assert "secrets." not in path.read_text(), path.name


def test_author_checkbox_cannot_satisfy_review_gate() -> None:
    head = "e" * 40
    body_only = [{"user": {"login": "author"}, "body": f"- [x] reviewed review-attested: {head}"}]
    assert not review.evaluate([], body_only, {"owner"}, head)[0]


def test_review_uses_latest_decision_and_base_owners() -> None:
    head = "f" * 40
    owners = {"maint"}
    approve = {"state": "APPROVED", "user": {"login": "maint"}, "commit_id": head}
    changes = {"state": "CHANGES_REQUESTED", "user": {"login": "maint"}, "commit_id": head}
    assert review.evaluate([approve], [], owners, head)[0]
    assert not review.evaluate([approve, changes], [], owners, head)[0]
    assert review.evaluate([changes, approve], [], owners, head)[0]
    assert not review.evaluate([approve], [], {"someone-else"}, head)[0]


def test_review_workflow_does_not_read_codeowners_from_the_checkout() -> None:
    text = (ROOT / ".github/workflows/reusable-review.yml").read_text()
    assert "--codeowners" not in text
    assert "--base-sha" in text
    assert "checkout" not in text
    assert '--review-policy "$REVIEW_POLICY"' in text
