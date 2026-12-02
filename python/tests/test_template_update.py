"""S01: copier update keeps seed edits, refreshes exact files and reports drift."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from copier import run_update

from helpers import SHA, git, make_template, render
from repo_standard import tasks
from repo_standard.cli import main
from repo_standard.config import load_answers, load_config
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
