"""Forgejo PR review record and API fixtures."""

import json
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
        (f"```markdown\n{RECORD}```\n", False),
        (f"## Summary\n\nUpdated the project.\n\n{RECORD}\n## Checklist\n", True),
    ],
)
def test_review_record(body: str, ok: bool) -> None:
    assert review.evaluate_forgejo(body, HEAD)[0] is ok


@pytest.mark.parametrize(
    ("env", "api"),
    [
        ("GITHUB_API_URL", "https://forgejo.example.org/forge/api/v1"),
        ("GITHUB_SERVER_URL", "https://forgejo.example.org/forge"),
    ],
)
def test_cli_reads_live_pr_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, env: str, api: str
) -> None:
    def api_request(request: Request, *, timeout: float) -> object:
        assert timeout > 0
        assert (
            request.full_url == "https://forgejo.example.org/forge/api/v1/repos/demo/tool/pulls/42"
        )
        assert request.get_header("Authorization") == "token fixture"
        return payload.open("rb")

    payload = tmp_path / "pull.json"
    monkeypatch.delenv("GITHUB_API_URL", raising=False)
    monkeypatch.delenv("GITHUB_SERVER_URL", raising=False)
    monkeypatch.setenv(env, api)
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    monkeypatch.setattr(review, "urlopen", api_request)
    args = ["review", "--forge", "forgejo", "--repo", "demo/tool", "--pr", "42", "--head-sha", HEAD]
    payload.write_text(json.dumps({"body": RECORD, "head": {"sha": HEAD}}))
    assert main(args) == 0
    payload.write_text(json.dumps({"body": RECORD, "head": {"sha": "b" * 40}}))
    assert main(args) == 4
    payload.write_text("invalid JSON")
    assert main(args) == 5
