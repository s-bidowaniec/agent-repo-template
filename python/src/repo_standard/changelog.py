"""Assemble release notes from independent fragments and protect release history."""

from __future__ import annotations

import re
import subprocess
import tempfile
import tomllib
from collections.abc import Mapping
from datetime import date
from pathlib import Path

from repo_standard.config import VERSION_PATTERN, ConfigError
from repo_standard.findings import Finding
from repo_standard.paths import confined_path
from repo_standard.repo_files import list_files

CHANGELOG = "CHANGELOG.md"
UNRELEASED = "## [Unreleased]"
CATEGORIES = ("Breaking", "Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")
FRAGMENT = re.compile(r"changelog\.d/[a-z0-9]+(?:-[a-z0-9]+)*\.([a-z]+)\.md")
RELEASE = re.compile(rf"^## \[({VERSION_PATTERN})\] - ([0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})$", re.M)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        check=True,
    ).stdout


def read_history(root: Path) -> str:
    """Read the repository-owned history."""
    return confined_path(root, CHANGELOG).read_text(encoding="utf-8")


def _fragment_paths(paths: list[str]) -> list[str]:
    return sorted(
        path for path in paths if path.startswith("changelog.d/") and path.endswith(".md")
    )


def read_fragments(root: Path) -> dict[str, str]:
    """Read fragments visible to Git, including new files before staging."""
    return {
        path: confined_path(root, path).read_text(encoding="utf-8")
        for path in _fragment_paths(list_files(root))
    }


def _sections(fragments: Mapping[str, str]) -> str:
    groups: dict[str, list[str]] = {category: [] for category in CATEGORIES}
    for path, body in sorted(fragments.items()):
        match = FRAGMENT.fullmatch(path)
        category = match[1].capitalize() if match else ""
        if category not in groups:
            raise ConfigError(f"{path}: expected changelog.d/<unique-slug>.<category>.md")
        if not body.strip() or re.search(r"^\s*#{1,6}\s", body, re.M):
            raise ConfigError(f"{path}: a fragment must contain an entry without headings")
        lines = body.strip().splitlines()
        groups[category].append("- " + "\n  ".join(lines))
    return "\n\n".join(
        f"### {category}\n\n" + "\n".join(entries)
        for category, entries in groups.items()
        if entries
    )


def _release_slot(history: str) -> tuple[str, str]:
    headings = list(re.finditer(r"^## .*?$", history, re.M))
    if not headings or headings[0][0] != UNRELEASED:
        raise ConfigError("CHANGELOG.md must start its release history with ## [Unreleased]")
    heading = headings[0]
    next_release = headings[1].start() if len(headings) > 1 else len(history)
    if history[heading.end() : next_release].strip():
        raise ConfigError("move unreleased CHANGELOG.md entries into changelog.d/")
    return history[: heading.end()], history[next_release:]


def assemble(history: str, fragments: Mapping[str, str], version: str, released: str) -> str:
    """Insert a dated release while preserving the previous release history."""
    if not re.fullmatch(VERSION_PATTERN, version):
        raise ConfigError("release version must be X.Y.Z or X.Y.ZrcN")
    try:
        iso_date = date.fromisoformat(released).isoformat()
    except ValueError as exc:
        raise ConfigError("release date must be YYYY-MM-DD") from exc
    if iso_date != released:
        raise ConfigError("release date must be YYYY-MM-DD")
    if re.search(rf"^## \[{re.escape(version)}\](?:\s|$)", history, re.M):
        raise ConfigError(f"release {version} already exists in CHANGELOG.md")
    prefix, suffix = _release_slot(history)
    sections = _sections(fragments)
    if not sections:
        raise ConfigError("no release notes in changelog.d/")
    entry = f"## [{version}] - {released}\n\n{sections}\n"
    return f"{prefix}\n\n{entry}" + (f"\n{suffix}" if suffix else "")


def write_release(root: Path, release: str, fragments: Mapping[str, str]) -> None:
    """Replace the history before removing entries preserved in the release."""
    history = confined_path(root, CHANGELOG)
    consumed = [confined_path(root, path) for path in fragments]
    with tempfile.TemporaryDirectory(dir=root) as temporary:
        pending = Path(temporary) / CHANGELOG
        pending.write_text(release, encoding="utf-8", newline="\n")
        pending.chmod(history.stat().st_mode)
        pending.replace(history)
    for path in consumed:
        path.unlink()


def _common_base(root: Path, base: str) -> str:
    base_commit = _git(
        root, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"
    ).strip()
    return _git(root, "merge-base", "HEAD", base_commit).strip()


def _check_pr(root: Path, common: str, history: str, fragments: Mapping[str, str]) -> None:
    paths = _git(root, "ls-tree", "-r", "--name-only", "-z", common, "--", CHANGELOG, "changelog.d")
    base_paths = set(paths.split("\0"))
    if CHANGELOG not in base_paths:
        return  # The first adoption may add the release history.
    old_history = _git(root, "show", f"{common}:{CHANGELOG}").replace("\r\n", "\n")
    removed = set(_fragment_paths(sorted(base_paths))) - fragments.keys()
    if old_history == history and not removed:
        return
    release = RELEASE.search(history)
    if release and not fragments and removed:
        old_fragments = {path: _git(root, "show", f"{common}:{path}") for path in removed}
        if history == assemble(old_history, old_fragments, *release.groups()):
            return
    raise ConfigError(
        "add changelog.d fragments; change CHANGELOG.md only with the release assembler"
    )


def check_changelog(
    root: Path, base: str | None = None, *, release_ready: bool = False
) -> list[Finding]:
    """Validate fragment inputs and reject direct changelog edits in pull requests."""
    try:
        history, fragments = read_history(root), read_fragments(root)
        _release_slot(history)
        _sections(fragments)
        if release_ready and fragments:
            return [
                Finding(
                    "STD-010.changelog", CHANGELOG, "assemble pending fragments before releasing"
                )
            ]
        if base:
            _check_pr(root, _common_base(root, base), history, fragments)
    except subprocess.CalledProcessError:
        return [Finding("STD-010.changelog", CHANGELOG, "cannot compare the protected merge base")]
    except (OSError, UnicodeError, ConfigError) as exc:
        return [Finding("STD-010.changelog", CHANGELOG, str(exc))]
    return []


def check_configured_changelog(root: Path, enabled: bool, base: str | None) -> list[Finding]:
    """Keep legacy checks compatible while guarding repositories that adopted fragments."""
    if base is None:
        return check_changelog(root) if enabled else []
    try:
        common = _common_base(root, base)
        if not _git(root, "ls-tree", common, "--", ".repo-standard.toml"):
            return check_changelog(root) if enabled else []
        cfg = tomllib.loads(_git(root, "show", f"{common}:.repo-standard.toml"))
        settings = cfg.get("aggregates", {})
        if not isinstance(settings, dict) or settings.get("generated") is not True:
            return check_changelog(root) if enabled else []
        if not enabled:
            raise ConfigError("aggregates.generated cannot be disabled after adoption")
        history, fragments = read_history(root), read_fragments(root)
        _release_slot(history)
        _sections(fragments)
        _check_pr(root, common, history, fragments)
    except subprocess.CalledProcessError:
        return [Finding("STD-010.changelog", CHANGELOG, "cannot compare the protected merge base")]
    except (OSError, UnicodeError, ValueError) as exc:
        return [Finding("STD-010.changelog", CHANGELOG, str(exc))]
    return []
