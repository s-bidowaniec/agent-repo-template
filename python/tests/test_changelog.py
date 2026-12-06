from pathlib import Path

from helpers import git
from repo_standard.changelog import check_configured_changelog
from repo_standard.cli import main

HISTORY = "# Changelog\n\n## [Unreleased]\n\n## [1.0.0] - 2026-01-01\n\n- Initial release.\n"


def test_release_guard_accepts_only_the_assembled_history(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    history = tmp_path / "CHANGELOG.md"
    history.write_text(HISTORY, encoding="utf-8")
    fragments = tmp_path / "changelog.d"
    fragments.mkdir()
    entry = fragments / "42-fix.fixed.md"
    entry.write_text("Correct the example.\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "Start release history")
    base = git(tmp_path, "rev-parse", "HEAD").strip()
    check = ["changelog", "--root", str(tmp_path), "--base", base]
    assert main(check) == 0
    history.write_text(HISTORY.replace("Initial", "Edited"), encoding="utf-8")
    assert main(check) == 4
    history.write_text(HISTORY, encoding="utf-8")
    entry.unlink()
    assert main(check) == 4
    entry.write_text("Correct the example.\n", encoding="utf-8")
    assert (
        main(["changelog", "--root", str(tmp_path), "--release", "1.1.0", "2026-01-15", "--write"])
        == 0
    )
    assert not entry.exists()
    assert history.read_text() == HISTORY.replace(
        "## [1.0.0]", "## [1.1.0] - 2026-01-15\n\n### Fixed\n\n- Correct the example.\n\n## [1.0.0]"
    )
    assert main(check) == 0
    assert main(["changelog", "--root", str(tmp_path), "--base", "missing-ref"]) == 4
    history.write_text(history.read_text().replace("Correct", "Alter"), encoding="utf-8")
    assert main(check) == 4


def test_pull_requests_cannot_turn_off_changelog_protection(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    config = tmp_path / ".repo-standard.toml"
    config.write_text("[aggregates]\ngenerated = true\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "Enable per-change files")
    assert [f.rule for f in check_configured_changelog(tmp_path, False, "main")] == [
        "STD-010.changelog"
    ]
