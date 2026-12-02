"""STD-090: file size and language heuristics (warnings, never blockers)."""

from __future__ import annotations

import fnmatch
import re
import tomllib
from pathlib import Path

from repo_standard.findings import Finding
from repo_standard.repo_files import list_files, read_text

POLISH = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
LANG_SUFFIXES = (".md", ".py", ".rs", ".toml", ".yml", ".yaml")
LANG_SKIP = ("tests/fixtures/", "docs/NAMESPACES")
WARN_LINES = 500
NOISE_THRESHOLD = 3


def _too_long(root: Path, rel: str) -> bool:
    nonblank = sum(1 for line in read_text(root, rel).splitlines() if line.strip())
    return nonblank > WARN_LINES


def _language_exempt(root: Path) -> list[str]:
    """Return globs of registered deliberate non-English fixtures (``.standard/fixtures.toml``)."""
    reg = root / ".standard" / "fixtures.toml"
    if not reg.is_file():
        return []
    data = tomllib.loads(reg.read_text(encoding="utf-8"))
    return [str(p) for p in data.get("language_paths", [])]


def _not_english(root: Path, rel: str, exempt: list[str]) -> bool:
    if not rel.endswith(LANG_SUFFIXES) or rel.startswith(LANG_SKIP):
        return False
    if any(fnmatch.fnmatch(rel, g) for g in exempt):
        return False
    return len(POLISH.findall(read_text(root, rel))) >= NOISE_THRESHOLD


def check_hygiene(root: Path) -> list[Finding]:
    """Warn on large source files and on text that is probably not English."""
    findings: list[Finding] = []
    exempt = _language_exempt(root)
    for rel in list_files(root):
        if rel.endswith((".py", ".rs")) and _too_long(root, rel):
            findings.append(
                Finding(
                    "STD-090.file-size", rel, "more than 500 non-blank lines; consider splitting"
                )
            )
        if _not_english(root, rel, exempt):
            findings.append(
                Finding(
                    "STD-090.language",
                    rel,
                    "probably non-English text (heuristic); English is required",
                )
            )
    return findings
