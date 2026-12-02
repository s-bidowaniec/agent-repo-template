"""S01: copier update keeps seed edits, refreshes exact files and reports drift."""

from __future__ import annotations

from pathlib import Path

import pytest
from copier import run_update

from helpers import SHA, git, make_template, render
from repo_standard.drift import check_drift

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
    dst = render(template_src, tmp_path / "proj", profile="mixed", adopt_existing="true")
    owned = {
        "README.md": "# mine\n",
        "pyproject.toml": "[project]\nname = 'mine'\n",
        "Cargo.toml": "[workspace]\n",
        "crates/mine/src/lib.rs": "// mine\n",
        "python/src/mine/__init__.py": "# mine\n",
        "justfile": "default:\n\t@true\n",
        "docs/adr/0001-mine.md": "# adr\n",
    }
    for rel, text in owned.items():
        path = dst / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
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
