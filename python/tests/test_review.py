"""Shared PR review record and forge API fixtures."""

import base64
import json
import subprocess
from pathlib import Path
from urllib.request import Request

import pytest

from repo_standard import review
from repo_standard.cli import main

HEAD = "a" * 40
RECORD = (
    "## Review record\n\n"
    "- Implementing model: Model A\n"
    "- Reviewing model: Model B\n"
    f"- Reviewed head SHA: {HEAD}\n"
)
QUALIFIED = RECORD.replace("## Review record", "## Review record (behavioral changes)")


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        (RECORD.replace("## Review record", "## Verification"), False),
        (RECORD.replace("Model B", "pending"), False),
        (RECORD.replace("Model B", "model A"), False),
        (RECORD.replace(HEAD, "b" * 40), False),
        (RECORD.replace("- Reviewing model:", "## Verification\n- Reviewing model:"), False),
        (RECORD.replace("Model B", ""), False),
        (RECORD + RECORD, False),
        (QUALIFIED, True),
        (QUALIFIED + RECORD, False),
        (QUALIFIED.replace("Model B", "pending"), False),
        (QUALIFIED.replace("Model B", "Model A"), False),
        (QUALIFIED.replace(HEAD, "b" * 40), False),
        (RECORD.replace("Review record", "Review record (behavioral changes) notes"), False),
        (f"```markdown\n{RECORD}```\n", False),
        (f"## Summary\n\nUpdated the project.\n\n{RECORD}\n## Checklist\n", True),
    ],
)
def test_review_record(body: str, ok: bool) -> None:
    assert review.evaluate_review_record(body, HEAD)[0] is ok


@pytest.mark.parametrize(
    ("body", "live_head", "code"),
    [
        pytest.param(RECORD, HEAD, 0, id="pass"),
        pytest.param(RECORD.replace("Model B", "model A"), HEAD, 4, id="same-model"),
        pytest.param(RECORD.replace("Model B", "PeNdInG"), HEAD, 4, id="pending"),
        pytest.param(RECORD.replace(HEAD, "b" * 40), HEAD, 4, id="stale-record"),
        pytest.param("## Summary\n\nUpdated the project.", HEAD, 4, id="missing-record"),
        pytest.param(None, HEAD, 4, id="empty-body"),
        pytest.param(RECORD, "b" * 40, 4, id="stale-event"),
    ],
)
def test_github_model_record(
    monkeypatch: pytest.MonkeyPatch, body: str | None, live_head: str, code: int
) -> None:
    def gh(command: list[str], **kwargs: bool) -> subprocess.CompletedProcess[str]:
        assert command == ["gh", "api", "repos/demo/tool/pulls/42"]
        assert kwargs["check"]
        payload = json.dumps({"body": body, "head": {"sha": live_head}})
        return subprocess.CompletedProcess(command, 0, stdout=payload)

    monkeypatch.setattr(subprocess, "run", gh)
    assert main(["review", "--repo", "demo/tool", "--pr", "42", "--head-sha", HEAD]) == code


def test_github_owner_approval_uses_base_maintainers(monkeypatch: pytest.MonkeyPatch) -> None:
    def gh(command: list[str], **kwargs: bool) -> subprocess.CompletedProcess[str]:
        if command[2].startswith("repos/demo/tool/contents/"):
            assert command[2] == f"repos/demo/tool/contents/.github/CODEOWNERS?ref={base}"
            output = base64.b64encode(b"* @maintainer\n").decode()
        else:
            assert command[2] == "--paginate"
            output = json.dumps(responses[command[3]])
        return subprocess.CompletedProcess(command, 0, stdout=output)

    base = "c" * 40
    responses = {
        "repos/demo/tool/pulls/42/reviews": [],
        "repos/demo/tool/issues/42/comments": [
            {"user": {"login": "maintainer"}, "body": f"review-attested: {HEAD}"},
        ],
    }
    monkeypatch.setattr(subprocess, "run", gh)
    assert (
        main(
            [
                "review",
                "--review-policy",
                "owner-approval",
                "--repo",
                "demo/tool",
                "--pr",
                "42",
                "--head-sha",
                HEAD,
                "--base-sha",
                base,
            ]
        )
        == 0
    )


@pytest.mark.parametrize(
    ("env", "api", "token_env"),
    [
        ("GITHUB_API_URL", "https://forgejo.example.org/forge/api/v1", "GITHUB_TOKEN"),
        ("GITHUB_SERVER_URL", "https://forgejo.example.org/forge", "GITHUB_TOKEN"),
        ("FORGEJO_API_URL", "https://forgejo.example.org/forge/api/v1", "FORGEJO_TOKEN"),
    ],
)
def test_cli_reads_live_pr_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: str, api: str, token_env: str
) -> None:
    def api_request(request: Request, *, timeout: float) -> object:
        assert timeout > 0
        assert (
            request.full_url == "https://forgejo.example.org/forge/api/v1/repos/demo/tool/pulls/42"
        )
        assert request.get_header("Authorization") == "token fixture"
        return payload.open("rb")

    payload = tmp_path / "pull.json"
    for name in (
        "GITHUB_API_URL",
        "GITHUB_SERVER_URL",
        "GITHUB_TOKEN",
        "FORGEJO_API_URL",
        "FORGEJO_TOKEN",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(env, api)
    monkeypatch.setenv(token_env, "fixture")
    monkeypatch.setattr(review, "urlopen", api_request)
    args = ["review", "--forge", "forgejo", "--repo", "demo/tool", "--pr", "42", "--head-sha", HEAD]
    payload.write_text(json.dumps({"body": RECORD, "head": {"sha": HEAD}}))
    assert main(args) == 0
    payload.write_text(json.dumps({"body": RECORD, "head": {"sha": "b" * 40}}))
    assert main(args) == 4
    payload.write_text("invalid JSON")
    assert main(args) == 5


def test_forgejo_owner_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    base = "c" * 40
    approval = {
        "id": 1,
        "submitted_at": "2026-01-01T00:00:00Z",
        "state": "APPROVED",
        "user": {"login": "maintainer"},
        "commit_id": HEAD,
    }
    changes = {**approval, "id": 2, "state": "REQUEST_CHANGES"}
    reviews = [approval]
    endpoints = {
        "repos/demo/tool/pulls/42": {"head": {"sha": HEAD}},
        f"repos/demo/tool/contents/.forgejo/CODEOWNERS?ref={base}": {
            "content": base64.b64encode(b"* @maintainer\n").decode()
        },
        "repos/demo/tool/pulls/42/reviews?page=1": reviews,
        "repos/demo/tool/pulls/42/reviews?page=2": [],
        "repos/demo/tool/issues/42/comments?page=1": [],
    }
    monkeypatch.setattr(review, "_forgejo_api", endpoints.__getitem__)
    assert review.run_forgejo_owner_review("demo/tool", 42, HEAD, base, set())[0] == 0
    reviews.append(changes)
    assert review.run_forgejo_owner_review("demo/tool", 42, HEAD, base, set())[0] == 4
    changes["dismissed"] = True
    assert review.run_forgejo_owner_review("demo/tool", 42, HEAD, base, set())[0] == 4
