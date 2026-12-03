"""Exercise required local checks through Just and the rendered quality gates."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from helpers import ROOT
from repo_standard.config import ConfigError, load_config
from repo_standard.quality import JUST, LOCAL_RUNNER, MANDATORY, run_quality


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / ".repo-standard.toml").write_text(
        'schema_version = "repo-standard-config/1"\nprofile = "python"\n'
        '[checks]\nrequired = ["local-first", "local-second"]\n',
        encoding="utf-8",
    )
    standard = "".join(f"{name}:\n    @echo {name}\n\n" for name in MANDATORY)
    (tmp_path / "justfile").write_text(
        'import "just.local"\ncheck: ' + " ".join((*MANDATORY, "repo-checks")) + "\n\n"
        f"repo-checks:\n    {LOCAL_RUNNER}\n\n{standard}",
        encoding="utf-8",
    )
    (tmp_path / "just.local").write_text(
        "local-first:\n    @echo first-ran\n\nlocal-second:\n    @echo second-ran\n",
        encoding="utf-8",
    )
    return tmp_path


@pytest.mark.parametrize("route", ["just", "ci"])
def test_both_entrypoints_run_all_required_local_recipes(repo: Path, route: str) -> None:
    env = dict(
        os.environ, PATH=os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"]))
    )
    if route == "ci":
        workflow = yaml.safe_load((ROOT / ".github/workflows/reusable-python.yml").read_text())
        step = next(
            item
            for item in workflow["jobs"]["check"]["steps"]
            if item.get("name") == "Run required repository checks"
        )
        command = ["bash", "-eu", "-c", step["run"]]
    else:
        command = [*JUST, "check"]
    result = subprocess.run(command, cwd=repo, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines()[-4:] == [
        "first-ran",
        "required repository check passed: local-first",
        "second-ran",
        "required repository check passed: local-second",
    ]


@pytest.mark.parametrize(
    ("recipe", "expected"),
    [
        ("@exit 23", "failed: local-first (exit 23)"),
        ('@echo "skip: capability absent"', "skipped: local-first"),
        ("@exit 77", "skipped: local-first"),
    ],
)
def test_required_check_failures(
    repo: Path, capsys: pytest.CaptureFixture[str], recipe: str, expected: str
) -> None:
    (repo / "just.local").write_text(
        f"local-first:\n    {recipe}\n\nlocal-second:\n    @echo second-ran\n", encoding="utf-8"
    )
    assert run_quality(repo, execute=True) == 4
    captured = capsys.readouterr()
    assert expected in captured.err
    assert "required repository check passed: local-second" in captured.out


def test_missing_recipe_and_missing_dependency_fail(repo: Path) -> None:
    justfile = repo / "justfile"
    justfile.write_text(justfile.read_text().replace(" build smoke", " build"), encoding="utf-8")
    with pytest.raises(ConfigError, match="all mandatory recipes"):
        run_quality(repo, execute=True)
    justfile.write_text(
        justfile.read_text().replace(" build repo-checks", " build smoke repo-checks"),
        encoding="utf-8",
    )
    (repo / "just.local").write_text("local-first:\n    @echo first-ran\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="missing required recipe: local-second"):
        run_quality(repo, execute=True)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX recipe signal")
def test_terminated_recipe_fails_required_check(repo: Path) -> None:
    (repo / "just.local").write_text(
        "local-first:\n    @kill -TERM $$\n\nlocal-second:\n    @echo second-ran\n",
        encoding="utf-8",
    )
    assert run_quality(repo, execute=True) == 4


@pytest.mark.parametrize(
    "required", ['["--list"]', '["local-a;echo"]', '["local-x","local-x"]', '"local-x"']
)
def test_required_config_rejects_non_recipe_values(repo: Path, required: str) -> None:
    config = repo / ".repo-standard.toml"
    text = config.read_text().split("required = ")[0]
    config.write_text(f"{text}required = {required}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"checks\.required"):
        load_config(repo)


@pytest.mark.parametrize("forge", ["github", "forgejo"])
def test_quality_aggregate_requires_each_child(renderer: Callable[..., Path], forge: str) -> None:
    root = renderer(forge=forge, capabilities='["windows"]')
    if forge == "github":
        filename, gate, required_job = ".github/workflows/ci.yml", "quality", "PYTHON_RESULT"
    else:
        filename, gate, required_job = ".forgejo/workflows/quality.yml", "gate", "WINDOWS_RESULT"
    workflow = yaml.load((root / filename).read_text(), Loader=yaml.BaseLoader)  # noqa: S506
    job = workflow["jobs"][gate]
    step = job["steps"][0]
    assert job["if"].startswith("always()")
    assert required_job in step["env"]
    if forge == "forgejo":
        assert job["needs"] == ["linux", "windows"]
        assert workflow["jobs"]["windows"]["runs-on"] == "windows"
    else:
        assert job["needs"] == ["gitleaks", "python"]
    required = dict.fromkeys(step["env"], "success")
    for outcome in ("success", "", "failure", "cancelled", "skipped"):
        env = dict(os.environ, **required)
        env[required_job] = outcome
        result = subprocess.run(
            ["bash", "-eu", "-c", step["run"]], env=env, capture_output=True, text=True, check=False
        )
        assert result.returncode == (0 if outcome == "success" else 1), result.stderr
