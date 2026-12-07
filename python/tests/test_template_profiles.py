"""S01: every profile renders, has no placeholder and no irrelevant language files."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from helpers import ROOT, SHA, git, render
from repo_standard.check import CheckOptions, run_check
from repo_standard.config import ConfigError, load_answers, load_config
from repo_standard.data import check_data
from repo_standard.dependencies import check_tool_pins
from repo_standard.docs import check_agents, check_placeholders
from repo_standard.drift import check_drift, check_version_sync
from repo_standard.review import evaluate_review_record

pytestmark = pytest.mark.slow
PROFILES = ["python", "rust", "mixed", "assets"]


@pytest.mark.parametrize("profile", PROFILES)
def test_profile_renders_cleanly(renderer: Callable[..., Path], profile: str) -> None:
    out = renderer(profile=profile)
    cfg = load_config(out)
    assert cfg.profile == profile
    assert check_placeholders(out) == []
    assert check_agents(out, cfg) == []
    findings = [
        f for f in check_data(out, cfg) if f.path != ".copier-answers.yml"
    ]  # _src_path is a local tmp path here
    assert findings == []
    text = "".join(
        p.read_text(errors="ignore")
        for p in out.rglob("*")
        if p.is_file() and p.name != ".copier-answers.yml"
    )
    assert not re.search(r"/home/|/run/" r"media|@\{|@%", text)


@pytest.mark.parametrize(
    ("profile", "has_rust", "has_py_pkg"),
    [
        ("python", False, True),
        ("rust", True, False),
        ("mixed", True, True),
        ("assets", False, True),
    ],
)
def test_language_files_follow_profile(
    renderer: Callable[..., Path], profile: str, has_rust: bool, has_py_pkg: bool
) -> None:
    out = renderer(profile=profile)
    assert (out / "Cargo.toml").exists() is has_rust
    assert (out / "crates").exists() is has_rust
    assert (out / "python" / "src").exists() is has_py_pkg
    assert (out / "pyproject.toml").exists()  # tooling lock exists for every profile


@pytest.mark.parametrize("profile", PROFILES)
def test_deny_recipe_names_skipped_audit(renderer: Callable[..., Path], profile: str) -> None:
    justfile = (renderer(profile=profile) / "justfile").read_text()
    deny = justfile.split("\ndeny:\n", 1)[1].split("\n\n", 1)[0].splitlines()
    cargo = (
        "    cargo deny check"
        if profile in ("rust", "mixed")
        else '    @echo "skip: cargo deny check (Rust capability absent)"'
    )
    assert deny == [cargo, "    uv run --locked repo-standard task pip-audit"]


def test_src_layout_profile(renderer: Callable[..., Path]) -> None:
    out = renderer(profile="python", python_layout="src")
    assert (out / "src" / "demo_tool" / "__init__.py").is_file()
    assert not (out / "python").exists()
    assert tomllib.loads((out / "pyproject.toml").read_text())["tool"]["mypy"]["strict"] is True


def test_public_mit_apache_has_license_files(renderer: Callable[..., Path]) -> None:
    out = renderer(profile="python", visibility="public", license_profile="MIT OR Apache-2.0")
    assert (out / "LICENSE-MIT").is_file()
    assert (out / "LICENSE-APACHE").is_file()
    assert not (out / "LICENSE").exists()


def test_proprietary_has_private_notice(renderer: Callable[..., Path]) -> None:
    out = renderer(profile="python")
    assert "No license is granted" in (out / "LICENSE").read_text()
    assert not (out / "LICENSE-MIT").exists()


def test_standard_sha_must_be_full(template_src: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="40-character"):
        render(template_src, tmp_path / "bad", standard_sha="abc123")


def test_ci_pins_everything_to_full_shas(renderer: Callable[..., Path]) -> None:
    out = renderer(profile="mixed")
    ci = (out / ".github/workflows/ci.yml").read_text()
    for ref in re.findall(r"uses:\s*(\S+)", ci):
        assert re.search(r"@[0-9a-f]{40}$", ref), ref
    assert "quality / gate" in ci
    assert "reusable-conformance.yml" not in ci


def test_github_standard_calls_the_pinned_release(renderer: Callable[..., Path]) -> None:
    out = renderer(forge="github")
    workflow = yaml.load(
        (out / ".github/workflows/standard.yml").read_text(),
        Loader=yaml.BaseLoader,  # noqa: S506
    )
    assert workflow["name"] == "standard"
    assert "pull_request" in workflow["on"]
    assert workflow["on"]["push"]["branches"] == ["main"]
    job = workflow["jobs"]["standard"]
    assert job["uses"].endswith(f"/reusable-conformance.yml@{SHA}")
    assert job["with"]["standard-sha"] == SHA


def test_rendered_pytest_pins_agree_with_standard(renderer: Callable[..., Path]) -> None:
    out = renderer()
    (out / "uv.lock").touch()
    assert check_tool_pins(out) == []
    toolchain = out / ".standard/toolchain.toml"
    pytest_pin = tomllib.loads(toolchain.read_text())["python"]["pytest"]
    toolchain.write_text(
        toolchain.read_text().replace(f'pytest = "{pytest_pin}"', 'pytest = "8.4.2"')
    )
    assert [(f.rule, f.detail) for f in check_tool_pins(out)] == [
        ("STD-020.toolchain-pin", "pytest")
    ]
    pyproject = out / "pyproject.toml"
    pyproject.write_text(pyproject.read_text().replace(f"pytest=={pytest_pin}", "pytest==8.4.2"))
    assert {(f.rule, f.detail) for f in check_tool_pins(out)} == {
        ("STD-020.toolchain-pin", "pytest"),
        ("STD-020.tool-pin", "pytest"),
    }


def test_rendered_duration_schemas_use_integer_milliseconds(renderer: Callable[..., Path]) -> None:
    schemas = renderer() / "schemas"
    envelope = json.loads((schemas / "cli-envelope.v1.schema.json").read_text())
    logs = json.loads((schemas / "log-record.v1.schema.json").read_text())
    expected = {"type": "integer", "minimum": 0}
    assert envelope["properties"]["meta"]["properties"]["duration_ms"] == expected
    assert logs["properties"]["duration_ms"] == expected


def test_rendered_line_endings_match_documentation(renderer: Callable[..., Path]) -> None:
    out = renderer()
    attributes = (out / ".gitattributes").read_text()
    assert "LF, including PowerShell. Batch and CMD scripts use CRLF." in attributes
    git(out, "init", "-q", "-b", "main")
    assert git(
        out, "check-attr", "eol", "--", "build.ps1", "build.bat", "build.cmd"
    ).splitlines() == ["build.ps1: eol: lf", "build.bat: eol: crlf", "build.cmd: eol: crlf"]


@pytest.mark.parametrize("forge", ["github", "forgejo"])
def test_forge_workflows_are_required_and_exact(renderer: Callable[..., Path], forge: str) -> None:
    out = renderer(forge=forge)
    answers = load_answers(out)
    assert load_config(out).forge == answers["forge"] == forge
    assert load_config(out).review_policy == answers["review_policy"] == "model-record"
    assert ("forgejo_runner" in answers) is (forge == "forgejo")
    workflow_dir = out / f".{forge}/workflows"
    other_dir = ".github" if forge == "forgejo" else ".forgejo"
    assert not (out / other_dir / "workflows").exists()
    workflow_names = {
        "standard.yml",
        "review.yml",
        "quality.yml" if forge == "forgejo" else "ci.yml",
    }
    assert {p.name for p in workflow_dir.iterdir()} == workflow_names

    answers["_src_path"] = "https://github.com/example/agent-repo-template.git"
    (out / ".copier-answers.yml").write_text(yaml.safe_dump(answers))
    (out / "uv.lock").write_text(
        'version = 1\n[[package]]\nname = "repo-standard"\n'
        f'source = {{ git = "{answers["_src_path"]}?rev={SHA}#{SHA}" }}\n'
    )
    git(out, "init", "-q", "-b", "main")
    git(out, "add", "-A")
    report = run_check(out)
    assert report.exit_code() == 0, report.as_dict()

    for managed_name in ("standard.yml", "review.yml"):
        managed = workflow_dir / managed_name
        managed.write_text(managed.read_text() + "\n# Local edit\n")
        rel = managed.relative_to(out).as_posix()
        assert ("STD-001.drift", rel) in {(f.rule, f.path) for f in run_check(out).blocking}

    shutil.rmtree(workflow_dir)
    findings = run_check(out, CheckOptions(with_drift=False)).blocking
    assert {f.path for f in findings if f.rule == "STD-010.missing-file"} == {
        f".{forge}/workflows/{name}" for name in workflow_names
    }


@pytest.mark.parametrize("runner_label", [None, "linux-x64"])
def test_forgejo_workflow_jobs(renderer: Callable[..., Path], runner_label: str | None) -> None:
    host = "https://forgejo.example.org/forge"
    runner_answers = {} if runner_label is None else {"forgejo_runner": runner_label}
    out = renderer(forge="forgejo", forgejo_url=host, **runner_answers)
    expected_runner = runner_label or "self-hosted"
    assert load_answers(out)["forgejo_runner"] == expected_runner
    workflows = out / ".forgejo/workflows"
    protection = (ROOT / "docs/branch-protection.md").read_text()
    for name, job_id in (("standard", "conformance"), ("quality", "gate"), ("review", "gate")):
        # BaseLoader keeps the Actions key `on` as a string and constructs only plain data.
        workflow = yaml.load(
            (workflows / f"{name}.yml").read_text(),
            Loader=yaml.BaseLoader,  # noqa: S506
        )
        assert workflow["name"] == name
        job = workflow["jobs"][job_id]
        assert job["name"] == job_id
        assert job["runs-on"] == expected_runner
        pr_event = "pull_request_target" if name == "review" else "pull_request"
        assert pr_event in workflow["on"]
        assert f"`{workflow['name']} / {job['name']} ({pr_event})`" in protection
        script = "\n".join(step["run"] for step in job["steps"])
        if name == "review":
            assert workflow["on"]["pull_request_target"]["types"] == [
                "opened",
                "reopened",
                "synchronize",
                "edited",
            ]
            assert workflow["concurrency"] == {
                "group": "${{ github.workflow }}-${{ github.event.pull_request.number }}",
                "cancel-in-progress": "false",
            }
            assert "repo-standard review --forge forgejo" in script
            assert job["steps"][-1]["env"]["REVIEW_POLICY"] == "model-record"
            assert "checkout" not in script
            assert "clone" not in script
        else:
            assert "pull_request" in workflow["on"]
            steps = workflow["jobs"]["linux"]["steps"] if name == "quality" else job["steps"]
            checkout, install, check = steps
            assert "toolchain.toml" in install["run"]
            assert checkout["env"]["FORGEJO_URL"] == host
            assert "--config-env=http.extraHeader=GIT_AUTH_HEADER clone" in checkout["run"]
            assert 'checkout --detach "$HEAD_SHA"' in checkout["run"]
            assert "JOB_TOKEN" not in check.get("env", {})
            if name == "quality":
                assert checkout["env"]["REPO_STANDARD_BASE"] == check["env"]["REPO_STANDARD_BASE"]
                assert 'fetch origin "$REPO_STANDARD_BASE"' in checkout["run"]
                pins = tomllib.loads((out / ".standard/toolchain.toml").read_text())["binaries"]
                assert (
                    f"uvx --no-config --from rust-just=={pins['just']} just check" in check["run"]
                )
                assert "repo-standard task check-graph" in check["run"]
                assert 'gitleaks_version="$(gitleaks version)"' in check["run"]
                assert f'[[ "$gitleaks_version" != "{pins["gitleaks"]}" ]]' in check["run"]


LIGHT_JOBS = {("standard", "conformance"), ("review", "gate"), ("quality", "gate")}


def _forgejo_runs_on(out: Path) -> dict[tuple[str, str], str]:
    runs_on = {}
    for path in sorted((out / ".forgejo/workflows").glob("*.yml")):
        # BaseLoader keeps the Actions key `on` as a string and constructs only plain data.
        workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)  # noqa: S506
        for job_id, job in workflow["jobs"].items():
            runs_on[(path.stem, job_id)] = job["runs-on"]
    return runs_on


def _assert_conformant(out: Path) -> None:
    answers = load_answers(out)
    answers["_src_path"] = "https://github.com/example/agent-repo-template.git"
    (out / ".copier-answers.yml").write_text(yaml.safe_dump(answers))
    (out / "uv.lock").write_text(
        'version = 1\n[[package]]\nname = "repo-standard"\n'
        f'source = {{ git = "{answers["_src_path"]}?rev={SHA}#{SHA}" }}\n'
    )
    git(out, "init", "-q", "-b", "main")
    git(out, "add", "-A")
    report = run_check(out)
    assert report.exit_code() == 0, report.as_dict()


@pytest.mark.parametrize("light_answer", [None, "", "  "])
@pytest.mark.parametrize("runner_label", [None, "linux-x64"])
def test_forgejo_light_runner_inherits_forgejo_runner(
    renderer: Callable[..., Path], runner_label: str | None, light_answer: str | None
) -> None:
    answers_in = {} if runner_label is None else {"forgejo_runner": runner_label}
    if light_answer is not None:
        answers_in["forgejo_light_runner"] = light_answer
    out = renderer(forge="forgejo", capabilities='["windows"]', **answers_in)
    expected_runner = runner_label or "self-hosted"
    answers = load_answers(out)
    assert answers["forgejo_runner"] == expected_runner
    # An inherited (empty) answer is not recorded, so later updates keep inheriting.
    assert "forgejo_light_runner" not in answers
    assert "forgejo_light_runner" not in (out / ".copier-answers.yml").read_text()
    runs_on = _forgejo_runs_on(out)
    assert {job: runs_on[job] for job in LIGHT_JOBS} == dict.fromkeys(LIGHT_JOBS, expected_runner)
    assert runs_on[("quality", "linux")] == expected_runner
    assert runs_on[("quality", "windows")] == "windows"
    assert 'runs-on: ""' not in "".join(
        p.read_text() for p in (out / ".forgejo/workflows").glob("*.yml")
    )
    _assert_conformant(out)


@pytest.mark.parametrize("light_answer", ["light", "light ", " light\t"])
def test_forgejo_light_runner_moves_only_light_jobs(
    renderer: Callable[..., Path], light_answer: str
) -> None:
    out = renderer(forge="forgejo", capabilities='["windows"]', forgejo_light_runner=light_answer)
    # A pasted label with surrounding whitespace is trimmed before rendering and persisting:
    # Forgejo matches runner labels exactly, so "light " would never be picked up.
    assert load_answers(out)["forgejo_light_runner"] == "light"
    runs_on = _forgejo_runs_on(out)
    assert {job for job, label in runs_on.items() if label == "light"} == LIGHT_JOBS
    assert runs_on[("quality", "linux")] == "self-hosted"
    assert runs_on[("quality", "windows")] == "windows"
    _assert_conformant(out)


def test_github_has_no_forgejo_light_runner(renderer: Callable[..., Path]) -> None:
    assert "forgejo_light_runner" not in load_answers(renderer())


def test_rendered_toolchain_comes_from_standard(renderer: Callable[..., Path]) -> None:
    out = renderer()
    assert (out / ".standard/toolchain.toml").read_bytes() == (
        ROOT / "standard/toolchain.toml"
    ).read_bytes()


@pytest.mark.parametrize("profile", ["rust", "mixed"])
def test_rust_build_pin_and_msrv(renderer: Callable[..., Path], profile: str) -> None:
    out = renderer(profile=profile)
    pins = tomllib.loads((out / ".standard/toolchain.toml").read_text())
    rust = pins["rust"]
    toolchain = out / "rust-toolchain.toml"
    text = toolchain.read_text()
    assert tomllib.loads(text)["toolchain"]["channel"] == rust["channel"] == "1.96.0"
    assert (
        tomllib.loads((out / "Cargo.toml").read_text())["workspace"]["package"]["rust-version"]
        == rust["msrv"]
        == "1.88"
    )
    assert "msrv" not in tomllib.loads((out / "clippy.toml").read_text())
    crate = tomllib.loads((out / "crates/demo-tool/Cargo.toml").read_text())
    assert crate["package"]["rust-version"] == {"workspace": True}
    workflow = yaml.load(
        (ROOT / ".github/workflows/reusable-rust.yml").read_text(),
        Loader=yaml.BaseLoader,  # noqa: S506
    )
    check, deny = (workflow["jobs"][job]["steps"][1] for job in ("check", "deny"))
    assert check["uses"] == f"dtolnay/rust-toolchain@{pins['actions']['dtolnay/rust-toolchain']}"
    deny_action = "EmbarkStudios/cargo-deny-action"
    assert deny["uses"] == f"{deny_action}@{pins['actions'][deny_action]}"
    assert check["with"]["toolchain"] == deny["with"]["rust-version"] == rust["channel"]
    assert rust["cargo-deny"] == "0.20.2"

    assert check_drift(out) == []
    toolchain.write_text(text.replace(rust["channel"], "1.88.0"))
    assert [(f.rule, f.path) for f in check_drift(out)] == [
        ("STD-001.drift", "rust-toolchain.toml")
    ]


def test_copier_owned_file_choices_match_manifest() -> None:
    manifest = tomllib.loads((ROOT / "standard/manifest.toml").read_text())
    choices = yaml.safe_load((ROOT / "copier.yml").read_text())["repo_owned_files"]["choices"]
    assert sorted(choices) == sorted(manifest["ownable"])


@pytest.mark.parametrize("policy", ["model-record", "owner-approval"])
def test_github_review_workflow(renderer: Callable[..., Path], policy: str) -> None:
    out = renderer(review_policy=policy)
    workflow = yaml.load(
        (out / ".github/workflows/review.yml").read_text(),
        Loader=yaml.BaseLoader,  # noqa: S506
    )
    assert load_config(out).review_policy == load_answers(out)["review_policy"] == policy
    assert workflow["name"] == "review"
    assert workflow["concurrency"] == {
        "group": "${{ github.workflow }}-${{ github.event.pull_request.number }}",
        "cancel-in-progress": "false",
        "queue": "max",
    }
    inputs = workflow["jobs"]["review"]["with"]
    assert inputs["review-policy"] == policy
    if policy == "model-record":
        assert "edited" in workflow["on"]["pull_request"]["types"]
        assert "bootstrap-maintainers" not in inputs
        head = "a" * 40
        body = (out / ".github/pull_request_template.md").read_text()
        body = (
            body.replace("Implementing model:", "Implementing model: Model A")
            .replace("Reviewing model: pending", "Reviewing model: Model B")
            .replace("Reviewed head SHA:", f"Reviewed head SHA: {head}")
        )
        assert evaluate_review_record(body, head)[0]
    else:
        assert workflow["on"]["pull_request_review"]["types"] == ["submitted", "dismissed"]
        assert inputs["bootstrap-maintainers"]


def test_review_policy_config_sync(renderer: Callable[..., Path]) -> None:
    out = renderer(forge="forgejo", review_policy="owner-approval")
    config_path = out / ".repo-standard.toml"
    answers = load_answers(out)
    cfg = load_config(out)
    workflow = (out / ".forgejo/workflows/review.yml").read_text()
    assert "REVIEW_POLICY: owner-approval" in workflow
    assert cfg.review_policy == answers["review_policy"] == "owner-approval"
    assert check_version_sync(out, cfg, answers) == []

    text = config_path.read_text()
    config_path.write_text(text.replace('review_policy = "owner-approval"\n', ""))
    cfg = load_config(out)
    assert cfg.review_policy == "model-record"
    assert [item.rule for item in check_version_sync(out, cfg, answers)] == [
        "STD-001.review-policy-mismatch"
    ]

    config_path.write_text(text.replace("owner-approval", "invalid"))
    with pytest.raises(ConfigError, match="review_policy"):
        load_config(out)


def test_mcp_prefix_config_sync(renderer: Callable[..., Path]) -> None:
    out = renderer(mcp_prefix="demo")
    cfg = load_config(out)
    answers = load_answers(out)
    assert cfg.mcp_prefix == answers["mcp_prefix"] == "demo"
    assert check_version_sync(out, cfg, answers) == []
    for prefix in ("", "other"):
        findings = check_version_sync(out, cfg, answers | {"mcp_prefix": prefix})
        assert [(item.rule, item.detail) for item in findings] == [
            ("STD-001.mcp-prefix-mismatch", "mcp_prefix")
        ]
    del answers["mcp_prefix"]
    assert check_version_sync(out, cfg, answers) == []


@pytest.mark.parametrize("profile", PROFILES)
def test_every_profile_has_a_contract_test(renderer: Callable[..., Path], profile: str) -> None:
    out = renderer(profile=profile)
    assert list((out / "tests" / "contract").glob("test_*.py"))


def test_adopt_existing_creates_no_seed_files(renderer: Callable[..., Path]) -> None:
    out = renderer(profile="mixed", adopt_existing="true")
    for seed in (
        "crates",
        "python",
        "justfile",
        "README.md",
        "docs/adr",
        "pyproject.toml",
        "Cargo.toml",
    ):
        assert not (out / seed).exists(), seed
    assert (out / ".editorconfig").is_file()
    assert (out / ".repo-standard.toml").is_file()


@pytest.mark.parametrize("profile", PROFILES)
def test_rendered_repo_passes_its_own_ruff_config(
    renderer: Callable[..., Path], profile: str
) -> None:
    out = renderer(profile=profile)
    for command in (["check", "."], ["format", "--check", "."]):
        result = subprocess.run(
            [sys.executable, "-m", "ruff", *command],
            cwd=out,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
