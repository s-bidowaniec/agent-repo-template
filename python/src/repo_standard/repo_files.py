"""Enumerate repository files the way Git sees them (tracked plus untracked, not ignored)."""

from __future__ import annotations

import subprocess
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".venv",
    "target",
    "node_modules",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}


def list_files(root: Path) -> list[str]:
    """Return repo-relative POSIX paths that a commit could contain."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=root,
            capture_output=True,
            check=True,
        ).stdout.decode("utf-8", "replace")
        return sorted(p for p in out.split("\0") if p and (root / p).is_file())
    except (OSError, subprocess.CalledProcessError):
        return sorted(
            p.relative_to(root).as_posix()
            for p in root.rglob("*")
            if p.is_file() and not SKIP_DIRS.intersection(p.relative_to(root).parts)
        )


def read_text(root: Path, rel: str) -> str:
    """Read a file as UTF-8, replacing undecodable bytes (checkers never crash on binary)."""
    return (root / rel).read_text(encoding="utf-8", errors="replace")
