"""Integration tests for managed build and installed-artifact tasks."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from helpers import git
from repo_standard.artifacts import RECEIPT, venv_python
from repo_standard.config import ConfigError
from repo_standard.tasks import task_build, task_smoke


def _package(
    root: Path, name: str, dependency: str = "", code: str = "", *, backend: str = "hatchling"
) -> Path:
    src = root / "src" / name
    src.mkdir(parents=True)
    (src / "__init__.py").write_text(code + "\n", encoding="utf-8")
    pyproject = root / "pyproject.toml"
    build = "hatchling.build" if backend == "hatchling" else "setuptools.build_meta"
    pyproject.write_text(
        f'[build-system]\nrequires = ["{backend}"]\nbuild-backend = "{build}"\n'
        f'[project]\nname = "{name}"\nversion = "1.0.0"\nrequires-python = ">=3.11"\n'
        f"dependencies = [{dependency}]\n",
        encoding="utf-8",
    )
    return pyproject


def _config(root: Path, extra: str = "") -> None:
    (root / ".repo-standard.toml").write_text(
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n' + extra,
        encoding="utf-8",
    )
    (root / ".copier-answers.yml").write_text("python_import: demo_tool\n", encoding="utf-8")
    (root / "demo_tool.py").write_text('raise RuntimeError("imported the checkout")\n')


def _build(root: Path) -> str:
    subprocess.run(["uv", "lock"], cwd=root, check=True)
    assert task_build(root) == 0
    data = json.loads((root / "dist" / RECEIPT).read_text(encoding="utf-8"))
    name: str = data["wheel"]["filename"]
    return f"dist/{name}"


def test_smoke_uses_locked_git_source(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream"
    _package(upstream, "demo_smoke_git_dep")
    git(upstream, "init", "-q", "-b", "main")
    git(upstream, "add", "pyproject.toml", "src")
    git(upstream, "commit", "-qm", "Git dependency")
    rev = git(upstream, "rev-parse", "HEAD").strip()

    root = tmp_path / "product"
    pyproject = _package(root, "demo_tool", '"demo-smoke-git-dep"', "import demo_smoke_git_dep")
    with pyproject.open("a") as out:
        out.write(
            "\n[tool.uv.sources]\n"
            f'demo-smoke-git-dep = {{ git = "{upstream.as_uri()}", rev = "{rev}" }}\n'
        )
    _config(root)
    _build(root)
    assert task_smoke(root) == 0


@pytest.mark.parametrize("backend", ["hatchling", "setuptools"])
def test_smoke_checks_installed_resources_and_metadata(
    tmp_path: Path, capfd: pytest.CaptureFixture[str], backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "synthetic checkout"
    temp = tmp_path / "smoke environment"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    pyproject = _package(project, "demo_tool", backend=backend)
    if backend == "setuptools":
        with pyproject.open("a", encoding="utf-8") as file:
            file.write('[tool.setuptools.package-data]\ndemo_tool = ["*.json", "py.typed"]\n')
    _config(project, '[smoke]\nscript = "tools/check_installed.py"\nfixtures = ["fixture.json"]\n')
    (project / "tools").mkdir()
    (project / "tools/check_installed.py").write_text(
        "import json\nimport sys\nfrom importlib.resources import files\nfrom pathlib import Path\n"
        'resource = files("demo_tool")\n'
        'assert resource.joinpath("py.typed").is_file()\n'
        'actual = json.loads(resource.joinpath("schema.json").read_text(encoding="utf-8"))\n'
        'assert actual == json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))\n'
        "assert sys.flags.isolated\n",
        encoding="utf-8",
    )
    (project / "fixture.json").write_text('{"format": 1}\n', encoding="utf-8")
    (project / "src/demo_tool/schema.json").write_text('{"format": 1}\n', encoding="utf-8")
    (project / "src/demo_tool/py.typed").touch()
    wheel = _build(project)
    (project / "dist/z_stale-9.0.0-py3-none-any.whl").touch()
    assert task_smoke(project, wheel) == 0
    assert '"version": "1.0.0"' in capfd.readouterr().out
    with pytest.raises(ConfigError, match="explicit wheel"):
        task_smoke(project, "dist/z_stale-9.0.0-py3-none-any.whl")
    (project / "src/demo_tool/schema.json").unlink()
    with pytest.raises(ConfigError, match="checkout changed"):
        task_smoke(project)
    assert task_build(project) == 0
    assert task_smoke(project) != 0


def test_smoke_rejects_replaced_artifact(tmp_path: Path) -> None:
    _package(tmp_path, "demo_tool")
    _config(tmp_path)
    artifact = _build(tmp_path)
    (tmp_path / artifact).write_bytes(b"synthetic stale artifact")
    with pytest.raises(ConfigError, match="differs from the current build"):
        task_smoke(tmp_path)


def test_smoke_cannot_import_a_module_available_only_from_checkout(tmp_path: Path) -> None:
    _package(tmp_path, "other_package")
    _config(tmp_path)
    _build(tmp_path)
    assert task_smoke(tmp_path) != 0


def test_smoke_refuses_source_only_non_git_runtime_dependency(tmp_path: Path) -> None:
    dependency = tmp_path / "upstream"
    _package(dependency, "source_only")
    subprocess.run(["uv", "build", "--sdist"], cwd=dependency, check=True)
    product = tmp_path / "product"
    pyproject = _package(product, "demo_tool", '"source-only"')
    with pyproject.open("a", encoding="utf-8") as file:
        file.write(
            "\n[tool.uv.sources]\n"
            'source-only = { path = "../upstream/dist/source_only-1.0.0.tar.gz" }\n'
        )
    _config(product)
    _build(product)
    assert task_smoke(product) == 5


def test_venv_interpreter_paths_keep_windows_spaces() -> None:
    root = Path("test checkout") / "isolated venv"
    assert venv_python(root, "win32") == root / "Scripts" / "python.exe"
    assert venv_python(root, sys.platform).parent.name in {"Scripts", "bin"}
