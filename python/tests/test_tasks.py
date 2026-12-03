"""Integration tests for managed tasks."""

import subprocess
from pathlib import Path

from helpers import git
from repo_standard.tasks import task_smoke


def _package(root: Path, name: str, dependency: str = "", code: str = "") -> Path:
    src = root / "src" / name
    src.mkdir(parents=True)
    (src / "__init__.py").write_text(code + '\n__version__ = "1.0.0"\n')
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        f'[project]\nname = "{name}"\nversion = "1.0.0"\nrequires-python = ">=3.11"\n'
        f"dependencies = [{dependency}]\n"
    )
    return pyproject


def test_smoke_uses_locked_git_source(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream"
    _package(upstream, "demo_smoke_git_dep")
    git(upstream, "init", "-q", "-b", "main")
    git(upstream, "add", "-A")
    git(upstream, "commit", "-qm", "Git dependency")
    rev = git(upstream, "rev-parse", "HEAD").strip()

    root = tmp_path / "product"
    pyproject = _package(root, "demo_tool", '"demo-smoke-git-dep"', "import demo_smoke_git_dep")
    with pyproject.open("a") as out:
        out.write(
            "\n[tool.uv.sources]\n"
            f'demo-smoke-git-dep = {{ git = "{upstream.as_uri()}", rev = "{rev}" }}\n'
        )
    (root / ".repo-standard.toml").write_text(
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n'
    )
    (root / ".copier-answers.yml").write_text("python_import: demo_tool\n")
    subprocess.run(["uv", "lock"], cwd=root, check=True)
    subprocess.run(["uv", "build", "--wheel"], cwd=root, check=True)
    (root / "demo_tool.py").write_text('raise RuntimeError("imported the checkout")\n')
    assert task_smoke(root) == 0
