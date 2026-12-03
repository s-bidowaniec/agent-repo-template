"""Helpers: render the template into disposable directories."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from copier import run_copy

ROOT = Path(__file__).resolve().parents[2]
SHA = "0123456789abcdef0123456789abcdef01234567"


def git(cwd: Path, *args: str) -> str:
    """Run git with a fixed identity."""
    env = ["-c", "user.email=test@users.noreply.github.com", "-c", "user.name=test"]
    return subprocess.run(
        ["git", *env, *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def render(src: Path, dest: Path, **answers: str) -> Path:
    """Render the template with defaults plus overrides."""
    data = {
        "project_slug": "demo-tool",
        "description": "Demo tool for tests",
        "standard_version": "1.0.0rc1",
        "standard_sha": SHA,
    }
    data.update(answers)
    run_copy(str(src), dest, data=data, defaults=True, overwrite=True, quiet=True, vcs_ref="HEAD")
    return dest


def make_template(
    dst: Path, base_tag: str | None = None, *, candidate_tag: str | None = None
) -> Path:
    """Commit a template fixture, optionally based on an actual release tag."""
    ignore = shutil.ignore_patterns(
        ".git", ".venv", "target", "__pycache__", "*.pyc", ".*_cache", "dist"
    )
    shutil.copytree(ROOT, dst, ignore=ignore)
    git(dst, "init", "-q", "-b", "main")
    if base_tag:
        git(dst, "fetch", str(ROOT), "tag", base_tag)
        git(dst, "reset", "--soft", "FETCH_HEAD")
    git(dst, "add", "-A")
    git(dst, "commit", "--allow-empty", "-qm", "template fixture")
    git(dst, "tag", candidate_tag or ("v1.0.0rc13" if base_tag else "v1.0.0rc1"))
    return dst
