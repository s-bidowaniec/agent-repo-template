"""S03: workflow policy. Aggregates are stable, refs are pinned, no unsafe triggers."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tarfile
import tomllib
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


@pytest.mark.parametrize(
    "path",
    [*WORKFLOWS, *(ROOT / "template/.forgejo/workflows").glob("*.jinja")],
    ids=lambda path: path.name,
)
def test_uv_workflows_use_toolchain_pins(path: Path) -> None:
    text = path.read_text()
    toolchain = tomllib.loads((ROOT / "standard/toolchain.toml").read_text())
    assert toolchain["python"]["uv"] not in text
    usage = re.search(r"\buvx? (?:run|sync|lock|--(?:from|no-config))\b", text)
    if usage:
        assert text.index("toolchain.toml") < usage.start()
        assert text.index("install-uv") < usage.start()


def test_uv_toolchain_has_a_digest_for_each_supported_platform() -> None:
    toolchain = tomllib.loads((ROOT / "standard/toolchain.toml").read_text())
    pin = toolchain["python"]["uv"]
    checksums = toolchain["binaries"]["uv_sha256"]
    assert set(checksums) == {
        f"{platform}_{arch}"
        for platform in ("linux", "macos", "windows")
        for arch in ("x64", "arm64")
    }
    script = (ROOT / "template/.standard/install-uv").read_text()
    assert pin not in script
    for digest in checksums.values():
        assert re.fullmatch(r"[a-f0-9]{64}", digest)
        assert digest not in script


@pytest.mark.skipif(sys.platform != "linux", reason="exercises the Linux installer")
def test_uv_installer_uses_toolchain_version_and_rejects_bad_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    curl = bin_dir / "curl"
    curl.write_text(
        '#!/bin/bash\n[[ "$*" == *"/releases/download/1.2.3/uv-"* ]] || exit 1\n'
        'cp "$UV_TEST_ARCHIVE" "${!#}"\n'
    )
    curl.chmod(0o755)
    uv = tmp_path / "uv"
    uv.write_text("#!/bin/bash\necho 'uv 1.2.3'\n")
    uv.chmod(0o755)
    archive_path = tmp_path / "artifact.tar.gz"
    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(uv, "uv-target/uv")

    path_file = tmp_path / "actions-path"
    monkeypatch.delenv("FORGEJO_PATH", raising=False)
    monkeypatch.setenv("GITHUB_PATH", str(path_file))
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setenv("UV_TEST_ARCHIVE", str(archive_path))
    monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    pin_file = tmp_path / "toolchain.toml"
    installer = ["bash", str(ROOT / "template/.standard/install-uv"), str(pin_file)]
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    pins = (
        '[python]\nuv = "1.2.3"\n[binaries.uv_sha256]\nlinux_x64 = "{sha}"\nlinux_arm64 = "{sha}"\n'
    )
    pin_file.write_text(pins.format(sha="0" * 64))
    failed = subprocess.run(installer, check=False, capture_output=True, text=True)
    assert failed.returncode != 0
    assert not path_file.exists()

    pin_file.write_text(pins.format(sha=digest))
    subprocess.run(installer, check=True, capture_output=True)
    installed = Path(path_file.read_text().strip()) / "uv"
    assert subprocess.check_output([installed, "--version"], text=True).strip() == "uv 1.2.3"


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
