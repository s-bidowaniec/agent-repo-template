"""S01: every profile renders, has no placeholder and no irrelevant language files."""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import render
from repo_standard.config import load_config
from repo_standard.data import check_data
from repo_standard.docs import check_agents, check_placeholders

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
    assert not re.search(r"/home/|/run/media|@\{|@%", text)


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
