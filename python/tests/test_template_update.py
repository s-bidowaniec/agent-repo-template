"""S01: copier update keeps seed edits, refreshes exact files and reports drift."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from copier import run_copy, run_update

from helpers import SHA, git, make_template, render
from repo_standard import tasks
from repo_standard.cli import main
from repo_standard.config import ConfigError, load_answers, load_config
from repo_standard.drift import check_drift, check_version_sync

pytestmark = pytest.mark.slow


def test_update_preserves_seed_and_refreshes_exact(tmp_path: Path) -> None:
    template_src = make_template(tmp_path / "tpl")
    dst = render(template_src, tmp_path / "proj", profile="python")
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "baseline")
    (dst / "README.md").write_text("# local seed edit\n")
    git(dst, "commit", "-qam", "seed edit")
    contributing = template_src / "template" / "CONTRIBUTING.md"
    contributing.write_text(contributing.read_text() + "\nA new standard rule.\n")
    git(template_src, "commit", "-qam", "standard change")
    git(template_src, "tag", "v1.0.0rc2")
    run_update(
        dst, vcs_ref="v1.0.0rc2", defaults=True, overwrite=True, quiet=True, skip_answered=True
    )
    assert (dst / "README.md").read_text() == "# local seed edit\n"
    assert "A new standard rule." in (dst / "CONTRIBUTING.md").read_text()
    assert not list(dst.rglob("*.rej"))


def test_rc15_forgejo_update_preserves_ratchet_state(tmp_path: Path) -> None:
    source = make_template(tmp_path / "tpl", base_tag="v1.0.0rc15", candidate_tag="v1.0.0rc16")
    dst = tmp_path / "project"
    old_sha = git(source, "rev-parse", "v1.0.0rc15^{commit}").strip()
    run_copy(
        str(source),
        dst,
        vcs_ref="v1.0.0rc15",
        data={
            "project_slug": "demo-tool",
            "description": "Synthetic ratchet consumer",
            "forge": "forgejo",
            "standard_version": "1.0.0rc15",
            "standard_sha": old_sha,
        },
        defaults=True,
        quiet=True,
    )
    baseline = dst / ".standard/baseline.json"
    config = dst / ".repo-standard.toml"
    empty = baseline.read_bytes()
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "Adopt rc15")
    run_update(dst, vcs_ref="v1.0.0rc16", defaults=True, overwrite=True, quiet=True)
    assert baseline.read_bytes() == empty
    assert load_config(dst).raw["checks"]["python_ratchet"] is False
    for workflow, base in (("standard", "BASE_SHA"), ("quality", "REPO_STANDARD_BASE")):
        rendered = (dst / f".forgejo/workflows/{workflow}.yml").read_text()
        assert "HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}" in rendered
        assert 'checkout --detach "$HEAD_SHA"' in rendered
        assert f'fetch origin "${base}"' in rendered
    assert not list(dst.rglob("*.rej"))

    config.write_text(config.read_text().replace("python_ratchet = false", "python_ratchet = true"))
    baseline.write_text(
        '{"findings": [{"rule": "STD-020.ruff", "fingerprint": "abcdef0123456789"}]}\n'
    )
    initialized = baseline.read_bytes()
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "Record repository-owned ratchet state")
    git(source, "commit", "--allow-empty", "-qm", "Synthetic subsequent release")
    git(source, "tag", "v1.0.0rc17")
    run_update(dst, vcs_ref="v1.0.0rc17", defaults=True, overwrite=True, quiet=True)
    assert baseline.read_bytes() == initialized
    assert load_config(dst).raw["checks"]["python_ratchet"] is True
    assert not list(dst.rglob("*.rej"))


_LIGHT_JOBS = {("standard", "conformance"), ("review", "gate"), ("quality", "gate")}


def _forgejo_runs_on(dst: Path) -> dict[tuple[str, str], str]:
    runs_on = {}
    for path in sorted((dst / ".forgejo/workflows").glob("*.yml")):
        # BaseLoader keeps the Actions key `on` as a string and constructs only plain data.
        workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)  # noqa: S506
        for job_id, job in workflow["jobs"].items():
            runs_on[(path.stem, job_id)] = job["runs-on"]
    return runs_on


def test_forgejo_light_runner_survives_successive_updates(tmp_path: Path) -> None:
    """Inherited light runners follow forgejo_runner; explicit overrides persist across updates."""
    source = make_template(tmp_path / "tpl", base_tag="v1.0.0rc18", candidate_tag="v1.0.0rc19")
    dst = tmp_path / "project"
    run_copy(
        str(source),
        dst,
        vcs_ref="v1.0.0rc18",
        data={
            "project_slug": "demo-tool",
            "description": "Synthetic light runner consumer",
            "forge": "forgejo",
            "standard_version": "1.0.0rc18",
            "standard_sha": git(source, "rev-parse", "v1.0.0rc18^{commit}").strip(),
        },
        defaults=True,
        quiet=True,
    )
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "Adopt rc18")
    tags = iter(f"v1.0.0rc{n}" for n in range(19, 30))

    def update(**data: str) -> tuple[dict[tuple[str, str], str], dict[str, Any]]:
        tag = next(tags)
        if tag != "v1.0.0rc19":
            git(source, "commit", "--allow-empty", "-qm", f"release {tag}")
            git(source, "tag", tag)
        run_update(dst, vcs_ref=tag, data=data, defaults=True, overwrite=True, quiet=True)
        assert not list(dst.rglob("*.rej"))
        git(dst, "add", "-A")
        git(dst, "commit", "--allow-empty", "-qm", f"Update to {tag}")
        workflows = "".join(p.read_text() for p in (dst / ".forgejo/workflows").glob("*.yml"))
        assert 'runs-on: ""' not in workflows
        return _forgejo_runs_on(dst), load_answers(dst)

    # (update data, expected light label, expected Linux label, recorded light answer)
    steps: list[tuple[dict[str, str], str, str, str | None]] = [
        # Update a pre-question repository with defaults: everything stays on forgejo_runner.
        ({}, "self-hosted", "self-hosted", None),
        # A later forgejo_runner change moves the inherited light jobs with it.
        (
            {"forgejo_runner": "replacement-runner"},
            "replacement-runner",
            "replacement-runner",
            None,
        ),
        # An explicit override is recorded and survives later forgejo_runner changes.
        ({"forgejo_light_runner": "light"}, "light", "replacement-runner", "light"),
        ({"forgejo_runner": "next-runner"}, "light", "next-runner", "light"),
        ({}, "light", "next-runner", "light"),
        # An explicit empty answer resets to inheritance instead of rendering an empty label.
        ({"forgejo_light_runner": ""}, "next-runner", "next-runner", None),
        ({"forgejo_runner": "final-runner"}, "final-runner", "final-runner", None),
        # A padded explicit label is trimmed in the workflows and in the recorded answer,
        # and the trimmed answer is kept by the next update.
        ({"forgejo_light_runner": " light "}, "light", "final-runner", "light"),
        ({}, "light", "final-runner", "light"),
        # A whitespace-only answer is an omitted inheritance answer.
        ({"forgejo_light_runner": "  "}, "final-runner", "final-runner", None),
    ]
    for data, light, linux, recorded in steps:
        runs_on, answers = update(**data)
        assert runs_on == {**dict.fromkeys(_LIGHT_JOBS, light), ("quality", "linux"): linux}, data
        assert answers.get("forgejo_light_runner") == recorded, data
    assert check_drift(dst) == []


def _commit_rc11_workflow_layout(source: Path, ci_rel: str, standard_rel: str) -> str:
    standard, ci = source / standard_rel, source / ci_rel
    rc11_job = standard.read_text().split("jobs:\n")[1]
    ci.write_text(
        ci.read_text()
        .replace("jobs:\n", f"jobs:\n{rc11_job}")
        .replace("needs: [gitleaks", "needs: [standard, gitleaks")
    )
    git(source, "rm", standard_rel)
    git(source, "commit", "-qam", "rc11 workflow layout")
    git(source, "tag", "v1.0.0rc11")
    return git(source, "rev-parse", "HEAD").strip()


@pytest.mark.parametrize("owned_ci", [False, True])
def test_github_update_moves_conformance_to_managed_workflow(
    tmp_path: Path, owned_ci: bool
) -> None:
    source = make_template(tmp_path / "tpl")
    ci_rel = "template/.github/workflows/ci.yml.jinja"
    standard_rel = "template/.github/workflows/standard.yml.jinja"
    old_sha = _commit_rc11_workflow_layout(source, ci_rel, standard_rel)
    dst = render(source, tmp_path / "proj", standard_version="1.0.0rc11", standard_sha=old_sha)
    workflows = dst / ".github/workflows"
    custom_ci = "name: custom\non: push\njobs: {}\n"
    if owned_ci:
        (workflows / "ci.yml").write_text(custom_ci)
        # Preserve the local workflow at a different path before installing the managed caller.
        (workflows / "standard.yml").write_text("name: local workflow\non: push\njobs: {}\n")
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "rc11 adoption")
    if owned_ci:
        git(dst, "mv", ".github/workflows/standard.yml", ".github/workflows/local.yml")
        git(dst, "commit", "-qm", "move repository-owned workflow")

    git(source, "restore", "--source=v1.0.0rc1", "--staged", "--worktree", ci_rel, standard_rel)
    git(source, "commit", "-qm", "separate conformance workflow")
    git(source, "tag", "v1.0.0rc12")
    answers = {"repo_owned_ci": owned_ci}
    for version in ("1.0.0rc12", "1.0.0rc13"):
        if version.endswith("13"):
            git(source, "commit", "--allow-empty", "-qm", "subsequent release")
            git(source, "tag", f"v{version}")
        sha = git(source, "rev-parse", "HEAD").strip()
        run_update(
            dst,
            vcs_ref=f"v{version}",
            data={**answers, "standard_version": version, "standard_sha": sha},
            defaults=True,
            overwrite=True,
            quiet=True,
        )
        answers = {}  # Later updates use the recorded ownership answer.
        assert load_answers(dst)["repo_owned_ci"] is owned_ci
        managed = (workflows / "standard.yml").read_text()
        assert f"reusable-conformance.yml@{sha}" in managed
        assert f"standard-sha: {sha}" in managed
        assert not list(dst.rglob("*.rej"))
        ci_text = (workflows / "ci.yml").read_text()
        if owned_ci:
            assert ci_text == custom_ci
            assert "name: local workflow" in (workflows / "local.yml").read_text()
        else:
            assert "reusable-conformance.yml" not in ci_text
        assert "<<<<<<<" not in ci_text + managed
        git(dst, "add", "-A")
        git(dst, "commit", "-qm", f"adopt {version}")


def test_drift_is_detected_in_exact_files(template_src: Path, tmp_path: Path) -> None:
    dst = render(template_src, tmp_path / "proj", profile="python")
    assert check_drift(dst) == []
    (dst / ".editorconfig").write_text("root = true\n")
    findings = check_drift(dst)
    assert [f.rule for f in findings] == ["STD-001.drift"]
    assert findings[0].path == ".editorconfig"
    assert SHA not in str(findings[0].as_dict())


def test_missing_managed_file_is_reported(template_src: Path, tmp_path: Path) -> None:
    dst = render(template_src, tmp_path / "proj", profile="python")
    (dst / "CONTRIBUTING.md").unlink()
    assert "STD-001.managed-missing" in {f.rule for f in check_drift(dst)}


def test_update_with_adopt_existing_never_deletes_repository_files(tmp_path: Path) -> None:
    template_src = make_template(tmp_path / "tpl")
    dst = tmp_path / "proj"
    owned = {
        "README.md": "# mine\n",
        "pyproject.toml": "[project]\nname = 'mine'\n",
        "Cargo.toml": "[workspace]\n",
        "crates/mine/src/lib.rs": "// mine\n",
        "python/src/mine/__init__.py": "# mine\n",
        "justfile": "default:\n\t@true\n",
        "docs/adr/0001-mine.md": "# adr\n",
        "tools/check_docs.py": "# local docs checker\n",
        "tools/check_no_data.py": "# local data checker\n",
    }
    for rel, text in owned.items():
        path = dst / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    render(template_src, dst, profile="mixed", adopt_existing="true")
    for rel, text in owned.items():
        assert (dst / rel).read_text() == text, rel
    assert check_drift(dst) == []
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "adopted")
    contributing = template_src / "template" / "CONTRIBUTING.md"
    contributing.write_text(contributing.read_text() + "\nAnother rule.\n")
    git(template_src, "commit", "-qam", "standard change")
    git(template_src, "tag", "v1.0.0rc2")
    run_update(
        dst, vcs_ref="v1.0.0rc2", defaults=True, overwrite=True, quiet=True, skip_answered=True
    )
    for rel, text in owned.items():
        assert (dst / rel).read_text() == text, rel
    assert "Another rule." in (dst / "CONTRIBUTING.md").read_text()


def _lock_pin(dst: Path, source: str, sha: str) -> None:
    (dst / "uv.lock").write_text(
        'version = 1\n[[package]]\nname = "repo-standard"\n'
        f'source = {{ git = "{source}?rev={sha}#{sha}" }}\n'
    )


@pytest.mark.parametrize("adopt_existing", [False, True])
def test_rc12_python_to_mixed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adopt_existing: bool
) -> None:
    source = make_template(tmp_path / "tpl", base_tag="v1.0.0rc12")
    old_sha = git(source, "rev-parse", "v1.0.0rc12^{commit}").strip()
    new_sha = git(source, "rev-parse", "HEAD").strip()
    url = "https://github.com/example/agent-repo-template.git"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{source.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", url)

    dst = tmp_path / "proj"
    data = {
        "project_slug": "demo-tool",
        "description": "Demo tool for tests",
        "standard_version": "1.0.0rc12",
        "standard_sha": old_sha,
        "profile": "python",
        "adopt_existing": adopt_existing,
    }
    if adopt_existing:
        render(source, dst, profile="mixed")
        (dst / "crates/demo-tool/src/lib.rs").write_text("//! Repository-owned crate.\n")
    run_copy(
        str(source), dst, vcs_ref="v1.0.0rc12", data=data, defaults=True, overwrite=True, quiet=True
    )
    saved = load_answers(dst)
    saved["_src_path"] = url
    (dst / ".copier-answers.yml").write_text(yaml.safe_dump(saved))
    _lock_pin(dst, url, old_sha)
    owned = dst / "python/src/demo_tool/__init__.py"
    owned.write_text('"""Repository-owned Python package."""\n')
    justfile = (dst / "justfile").read_bytes()
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "use rc12")

    def run(argv: list[str], cwd: Path) -> int:
        if argv == ["uv", "lock"]:
            _lock_pin(cwd, url, new_sha)
            return 0
        return subprocess.run(
            [sys.executable, "-m", "copier", *argv[4:]], cwd=cwd, check=True
        ).returncode

    monkeypatch.setattr(tasks, "_run", run)
    assert tasks.task_standard_update(dst, "1.0.0rc13", ["-d", "profile=mixed"]) == 0
    answers = load_answers(dst)
    cfg = load_config(dst)
    assert answers["profile"] == cfg.profile == "mixed"
    assert check_version_sync(dst, cfg, answers) == []
    assert check_drift(dst) == []
    assert owned.read_text() == '"""Repository-owned Python package."""\n'
    assert (dst / "justfile").read_bytes() == justfile
    assert "reusable-rust.yml" in (dst / ".github/workflows/ci.yml").read_text()
    crate_code = (dst / "crates/demo-tool/src/lib.rs").read_text()
    assert ("Repository-owned crate." in crate_code) is adopt_existing
    assert not list(dst.rglob("*.rej"))


@pytest.fixture
def release_update(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str, str, str]:
    template = make_template(tmp_path / "tpl")
    old_sha = git(template, "rev-parse", "HEAD").strip()
    dst = render(template, tmp_path / "proj", standard_sha=old_sha)
    answers = load_answers(dst)
    source = "https://github.com/example/agent-repo-template.git"
    answers["_src_path"] = source
    (dst / ".copier-answers.yml").write_text(yaml.safe_dump(answers))
    _lock_pin(dst, source, old_sha)
    git(dst, "init", "-q", "-b", "main")
    git(dst, "add", "-A")
    git(dst, "commit", "-qm", "adopted")
    git(template, "commit", "--allow-empty", "-qm", "next release")
    git(template, "tag", "v1.0.0rc2")
    new_sha = git(template, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{template.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", source)
    return dst, source, old_sha, new_sha


@pytest.mark.parametrize("plain_first", [False, True])
def test_update_answers_and_semantic_settings(
    release_update: tuple[Path, str, str, str], monkeypatch: pytest.MonkeyPatch, plain_first: bool
) -> None:
    dst, source, old_sha, new_sha = release_update

    if plain_first:
        subprocess.run(
            [sys.executable, "-m", "copier", "update", "--defaults", "--vcs-ref", "v1.0.0rc2"],
            cwd=dst,
            check=True,
        )
        current = load_answers(dst)
        findings = check_version_sync(dst, load_config(dst), current)
        assert [f.path for f in findings] == [".copier-answers.yml"]
        assert "just standard-update" in findings[0].message
        git(dst, "commit", "-qam", "plain update")

    commands: list[list[str]] = []

    def run(argv: list[str], cwd: Path) -> int:
        commands.append(argv)
        if argv == ["uv", "lock"]:
            _lock_pin(cwd, source, new_sha)
            return 0
        return subprocess.run(
            [sys.executable, "-m", "copier", *argv[4:]], cwd=cwd, check=True
        ).returncode

    monkeypatch.setattr(tasks, "_run", run)
    assert (
        main(
            [
                "task",
                "--root",
                str(dst),
                "standard-update",
                "--",
                "1.0.0rc2",
                "-d",
                "forge=forgejo",
                "-d",
                "forgejo_runner=linux runner",
                "--data",
                "review_policy=owner-approval",
            ]
        )
        == 0
    )
    updated = load_answers(dst)
    cfg = load_config(dst)
    assert updated["_commit"] == "v1.0.0rc2"
    assert updated["standard_sha"] == new_sha
    assert cfg.standard_version == "1.0.0rc2"
    assert cfg.forge == updated["forge"] == "forgejo"
    assert cfg.review_policy == updated["review_policy"] == "owner-approval"
    assert updated["forgejo_runner"] == "linux runner"
    assert 'runs-on: "linux runner"' in (dst / ".forgejo/workflows/review.yml").read_text()
    assert commands[-1] == ["uv", "lock"]
    assert check_version_sync(dst, cfg, updated) == []

    _lock_pin(dst, source, old_sha)
    findings = check_version_sync(dst, cfg, updated)
    assert [f.path for f in findings] == ["uv.lock"]
    assert "just standard-update" in findings[0].message


@pytest.mark.parametrize("capabilities", ['["windows", "mcp"]', '["windows", "mcp", "windows"]'])
def test_update_canonicalizes_capability_overrides(
    release_update: tuple[Path, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capabilities: str,
) -> None:
    dst, source, _, new_sha = release_update

    def run(argv: list[str], cwd: Path) -> int:
        if argv == ["uv", "lock"]:
            _lock_pin(cwd, source, new_sha)
            return 0
        return subprocess.run(
            [sys.executable, "-m", "copier", *argv[4:]], cwd=cwd, check=True
        ).returncode

    monkeypatch.setattr(tasks, "_run", run)
    assert tasks.task_standard_update(dst, "1.0.0rc2", ["-d", f"capabilities={capabilities}"]) == 0
    answers = load_answers(dst)
    cfg = load_config(dst)
    assert answers["capabilities"] == list(cfg.capabilities) == ["mcp", "windows"]
    assert cfg.standard_version == "1.0.0rc2"
    assert check_version_sync(dst, cfg, answers) == []


def test_update_preflights_invalid_semantic_file(
    release_update: tuple[Path, str, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    dst, _, _, _ = release_update
    (dst / "pyproject.toml").write_text("[tool.uv.sources\n")
    git(dst, "commit", "-qam", "Record malformed TOML")

    assert tasks.task_standard_update(dst, "1.0.0rc2", []) == 4
    assert "pyproject.toml" in capsys.readouterr().err
    assert git(dst, "status", "--porcelain") == ""


def test_update_reports_lock_failure_after_copier(
    release_update: tuple[Path, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dst, _, _, _ = release_update

    def run(argv: list[str], cwd: Path) -> int:
        if argv == ["uv", "lock"]:
            return 1
        return subprocess.run(
            [sys.executable, "-m", "copier", *argv[4:]], cwd=cwd, check=True
        ).returncode

    monkeypatch.setattr(tasks, "_run", run)
    assert tasks.task_standard_update(dst, "1.0.0rc2", []) == 1
    assert load_config(dst).standard_version == "1.0.0rc2"
    error = capsys.readouterr().err
    assert "uv lock" in error
    assert "Inspect git status and git diff before retrying" in error


@pytest.mark.parametrize(
    ("answers", "flag"),
    [
        ({}, '-d \'capabilities=["mcp", "windows"]\''),
        (
            {"capabilities": ["windows", "native"], "mcp_prefix": "demo"},
            '-d \'capabilities=["mcp", "windows"]\'',
        ),
        ({"capabilities": ["mcp", "windows"], "mcp_prefix": ""}, "-d mcp_prefix=demo"),
        ({"capabilities": ["mcp", "windows"], "mcp_prefix": "other"}, "-d mcp_prefix=demo"),
    ],
)
def test_sync_refuses_to_drop_declared_namespaces(
    tmp_path: Path, answers: dict[str, object], flag: str
) -> None:
    config = tmp_path / ".repo-standard.toml"
    declared = (
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n'
        'standard_version = "1.0.0rc1"\ncapabilities = ["mcp", "windows"]\nmcp_prefix = "demo"\n'
    )
    config.write_text(declared)
    (tmp_path / ".copier-answers.yml").write_text(yaml.safe_dump(answers))
    with pytest.raises(ConfigError) as error:
        tasks.sync_semantic_pins(tmp_path, "1.0.0rc2", SHA)
    assert flag in str(error.value)
    assert config.read_text() == declared


def test_update_preflights_stale_namespace_answers(
    release_update: tuple[Path, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    dst, source, _, new_sha = release_update
    config = dst / ".repo-standard.toml"
    config.write_text(
        config.read_text()
        .replace("capabilities = []", 'capabilities = ["mcp"]')
        .replace('mcp_prefix = ""', 'mcp_prefix = "demo"')
    )
    git(dst, "commit", "-qam", "Declare MCP capability")

    commands: list[list[str]] = []

    def run(argv: list[str], cwd: Path) -> int:
        commands.append(argv)
        if argv == ["uv", "lock"]:
            _lock_pin(cwd, source, new_sha)
            return 0
        return subprocess.run(
            [sys.executable, "-m", "copier", *argv[4:]], cwd=cwd, check=True
        ).returncode

    monkeypatch.setattr(tasks, "_run", run)
    assert tasks.task_standard_update(dst, "1.0.0rc2", []) == 4
    error = capsys.readouterr().err
    assert "-d 'capabilities=[\"mcp\"]'" in error
    assert "-d mcp_prefix=demo" in error
    assert commands == []
    assert git(dst, "status", "--porcelain") == ""

    overrides = shlex.split(error.split("Rerun with ", 1)[1].split(". For an intentional", 1)[0])
    assert tasks.task_standard_update(dst, "1.0.0rc2", overrides) == 0
    assert commands[-1] == ["uv", "lock"]
    answers = load_answers(dst)
    cfg = load_config(dst)
    assert answers["capabilities"] == list(cfg.capabilities) == ["mcp"]
    assert answers["mcp_prefix"] == cfg.mcp_prefix == "demo"
    assert check_version_sync(dst, cfg, answers) == []


@pytest.mark.parametrize(
    ("field", "original", "replacement", "answer"),
    [
        ("capabilities", '["mcp"]', "[]", []),
        ("mcp_prefix", '"demo"', '""', ""),
        ("mcp_prefix", '"demo"', '"other"', "other"),
    ],
)
def test_update_requires_committed_namespace_change_and_explicit_answer(
    release_update: tuple[Path, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    field: str,
    original: str,
    replacement: str,
    answer: str | list[str],
) -> None:
    dst, source, _, new_sha = release_update
    config = dst / ".repo-standard.toml"
    answers_path = dst / ".copier-answers.yml"
    answers = load_answers(dst)
    declared = 'capabilities = ["mcp"]\nmcp_prefix = "demo"'
    config.write_text(
        config.read_text()
        .replace("capabilities = []", declared.splitlines()[0])
        .replace('mcp_prefix = ""', declared.splitlines()[1])
    )
    answers_path.write_text(
        yaml.safe_dump(answers | {"capabilities": ["mcp"], "mcp_prefix": "demo"})
    )
    git(dst, "commit", "-qam", "Record MCP settings")

    commands: list[list[str]] = []

    def run(argv: list[str], cwd: Path) -> int:
        commands.append(argv)
        if argv == ["uv", "lock"]:
            _lock_pin(cwd, source, new_sha)
            return 0
        return subprocess.run(
            [sys.executable, "-m", "copier", *argv[4:]], cwd=cwd, check=True
        ).returncode

    monkeypatch.setattr(tasks, "_run", run)
    overrides = ["-d", f"{field}={replacement if isinstance(answer, list) else answer}"]
    assert tasks.task_standard_update(dst, "1.0.0rc2", overrides) == 4
    assert "commit the change to .repo-standard.toml first" in capsys.readouterr().err

    config.write_text(
        config.read_text().replace(f"{field} = {original}", f"{field} = {replacement}")
    )
    git(dst, "commit", "-qam", "Change declared settings")
    assert tasks.task_standard_update(dst, "1.0.0rc2", []) == 4
    assert f"Rerun with -d {shlex.quote(overrides[1])}." in capsys.readouterr().err
    assert commands == []
    assert git(dst, "status", "--porcelain") == ""

    assert tasks.task_standard_update(dst, "1.0.0rc2", overrides) == 0
    updated = load_answers(dst)
    cfg = load_config(dst)
    assert updated[field] == cfg.raw[field] == answer
    assert check_version_sync(dst, cfg, updated) == []
    assert not list(dst.rglob("*.rej"))


@pytest.mark.parametrize(
    ("config", "args", "message"),
    [
        ("capabilities = [", [], ".repo-standard.toml is not valid TOML"),
        (
            'capabilities = "mcp"',
            [],
            "capabilities in .repo-standard.toml must be a list of strings",
        ),
        ("capabilities = [1]", [], "capabilities in .repo-standard.toml must be a list of strings"),
        ("mcp_prefix = 42", [], "mcp_prefix in .repo-standard.toml must be a string"),
        ("", ["-d", "capabilities=mcp"], "pass capabilities as a list"),
        ("", ["-d", "capabilities=[mcp"], "pass capabilities as a list"),
    ],
)
def test_update_reports_invalid_namespace_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], config: str, args: list[str], message: str
) -> None:
    (tmp_path / ".repo-standard.toml").write_text(
        f'schema_version = "repo-standard-config/1"\nprofile = "python"\n{config}\n'
    )
    (tmp_path / ".copier-answers.yml").write_text("_src_path: https://example.org/template.git\n")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "Declare test configuration")
    assert tasks.task_standard_update(tmp_path, "1.0.0rc2", args) == 4
    assert f"standard-update: {message}" in capsys.readouterr().err


def test_update_reports_missing_answers_before_namespace_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".repo-standard.toml").write_text(
        'schema_version = "repo-standard-config/1"\nprofile = "python"\ncapabilities = ["mcp"]\n'
    )
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "Declare MCP before adoption")
    assert tasks.task_standard_update(tmp_path, "1.0.0rc2", []) == 5
    assert capsys.readouterr().err == (
        "standard-update: .copier-answers.yml is missing or empty. "
        "Adopt the repository with Copier first.\n"
    )
