"""Render and update synthetic GitHub and existing private Forgejo consumers."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest
import tomlkit
import yaml

from helpers import ROOT, git, make_template
from repo_standard.config import load_answers, load_config
from repo_standard.contract_checks import ENVELOPE, read_schema
from repo_standard.docs import check_agents, check_links
from repo_standard.drift import check_drift
from repo_standard.repo_files import list_files
from repo_standard.tasks import sync_semantic_pins

pytestmark = pytest.mark.slow
SOURCE = "https://github.com/example/agent-repo-template.git"
OWNED = (ENVELOPE, "CONTRIBUTING.md", "docs/tdd.md")


@pytest.fixture(scope="module")
def candidate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    source = make_template(
        tmp_path_factory.mktemp("standard-source") / "template",
        base_tag="v1.0.0rc13",
        candidate_tag="v1.0.0rc14",
    )
    git(source, "commit", "--allow-empty", "-qm", "Synthetic subsequent release")
    git(source, "tag", "v1.0.0rc15")
    return source


def _route(candidate: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{candidate.as_uri()}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", SOURCE)


def _pins(candidate: Path, version: str) -> dict[str, str]:
    sha = git(candidate, "rev-parse", f"v{version}^{{commit}}").strip()
    return {"standard_version": version, "standard_sha": sha}


def _copy(candidate: Path, project: Path, version: str, **answers: object) -> None:
    data = {
        "owner": "example",
        "project_slug": "demo-tool",
        "description": "Synthetic release consumer",
    }
    _copier("copy", version, {**data, **_pins(candidate, version), **answers}, SOURCE, str(project))


def _commit(project: Path, message: str) -> None:
    git(project, "add", "--", *list_files(project))
    git(project, "commit", "-qm", message)


def _update(candidate: Path, project: Path, version: str) -> None:
    pins = _pins(candidate, version)
    _copier("update", version, pins, str(project))
    sync_semantic_pins(project, version, pins["standard_sha"])
    assert not list(project.rglob("*.rej"))


def _copier(command: str, version: str, answers: Mapping[str, object], *paths: str) -> None:
    argv = [
        sys.executable,
        "-m",
        "copier",
        command,
        "--defaults",
        "--quiet",
        "--vcs-ref",
        f"v{version}",
    ]
    argv.extend(("--overwrite",) if command == "copy" else ("--conflict", "rej"))
    for key, value in answers.items():
        text = value if isinstance(value, str) else json.dumps(value)
        argv.extend(("--data", f"{key}={text}"))
    subprocess.run([*argv, *paths], check=True)


def test_rc13_github_consumer_updates_to_candidate(
    candidate: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _route(candidate, monkeypatch)
    project = tmp_path / "github-consumer"
    _copy(candidate, project, "1.0.0rc13")
    git(project, "init", "-q", "-b", "main")
    readme = project / "README.md"
    readme.write_text("# Repository-owned README\n", encoding="utf-8")
    _commit(project, "Adopt original release")
    _update(candidate, project, "1.0.0rc14")
    assert readme.read_text(encoding="utf-8") == "# Repository-owned README\n"
    assert "reusable-stage.yml" in (project / ".github/workflows/ci.yml").read_text()
    assert check_drift(project) == []


def _existing_python(repository: Path, skeleton: Path) -> None:
    repository.mkdir()
    shutil.copyfile(skeleton / "justfile", repository / "justfile")
    manifest = tomlkit.parse((skeleton / "pyproject.toml").read_text(encoding="utf-8"))
    manifest["build-system"] = {
        "requires": ["setuptools>=77"],
        "build-backend": "setuptools.build_meta",
    }
    tools = manifest["tool"]
    del tools["hatch"]
    tools["setuptools"] = {"package-data": {"demo_tool": ["*.json", "py.typed"]}}
    tools["mypy"]["files"] = ["src", "tests", "tools", "stage_contracts"]
    (repository / "pyproject.toml").write_text(manifest.as_string(), encoding="utf-8")
    package = repository / "src/demo_tool"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('"""Synthetic artifact package."""\n', encoding="utf-8")
    (package / "py.typed").touch()
    (package / "protocol.json").write_text('{"format": 1}\n', encoding="utf-8")
    (package / "__main__.py").write_text(
        '''"""Emit a synthetic success envelope."""

import json
import sys

result = {
    "ok": True,
    "data": {"format": 1},
    "error": None,
    "meta": {"duration_ms": 0.5, "truncated": False},
}
sys.stdout.buffer.write((json.dumps(result) + "\\n").encode("utf-8"))
''',
        encoding="utf-8",
    )


def _existing_policies(repository: Path) -> None:
    (repository / "docs").mkdir()
    (repository / "schemas").mkdir()
    (repository / "CONTRIBUTING.md").write_text("# Product contribution policy\n", encoding="utf-8")
    (repository / "docs/tdd.md").write_text("# Product TDD policy\n", encoding="utf-8")
    (repository / "docs/index.md").write_text("# Product documentation index\n", encoding="utf-8")
    (repository / "docs/claims.md").write_text("# Product claims policy\n", encoding="utf-8")
    source = ROOT / "template" / ENVELOPE
    schema = json.loads(source.read_text(encoding="utf-8"))
    schema["$id"] = "urn:fixture:owned-protocol:1"
    schema["properties"]["meta"]["properties"]["duration_ms"]["type"] = "number"
    (repository / ENVELOPE).write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    agents = [
        "# Product instructions",
        "",
        "Follow repo-standard/1.0.0rc14.",
        "",
    ]
    for section in (
        "Purpose",
        "Read first",
        "Commands",
        "Rules",
        "Data",
        "Layout",
        "Before you open a PR",
        "Handoff",
    ):
        agents.extend((f"## {section}", "", "Follow the product documentation.", ""))
    agents.extend(
        f"- Synthetic repository instruction {number}." for number in range(60 - len(agents))
    )
    (repository / "AGENTS.md").write_text("\n".join(agents) + "\n", encoding="utf-8")


def _qualify_forgejo_consumer(project: Path) -> None:
    config = project / ".repo-standard.toml"
    text = config.read_text(encoding="utf-8").replace(
        "agents_max_lines = 120", "agents_max_lines = 60"
    )
    text = text.replace("required = []", 'required = ["local-protocol", "local-docs"]')
    text += """
[smoke]
script = "tools/check_installed.py"
fixtures = ["src/demo_tool/protocol.json"]

[test_tiers]
roots = ["stage_contracts"]

[[test_tiers.selections]]
name = "stage-index"
mode = "collect"
selectors = ["stage_contracts"]

[[test_tiers.selections]]
name = "protocol-required"
mode = "required"
selectors = ["stage_contracts/test_protocol.py::test_protocol"]
producers = ["demo_tool"]

[[test_tiers.selections]]
name = "protocol-stage"
mode = "stage"
selectors = ["stage_contracts/test_protocol.py::test_protocol"]

[contract_evidence]
cli = ["protocol-required"]
"""
    config.write_text(text, encoding="utf-8")
    (project / "just.local").write_text(
        "local-protocol:\n"
        "    uv run --locked pytest stage_contracts/test_protocol.py::test_protocol\n\n"
        "local-docs:\n"
        "    uv run --locked repo-standard docs --root .\n",
        encoding="utf-8",
    )
    _artifact_fixture(project)
    docs = sorted(path.relative_to(project).as_posix() for path in (project / "docs").rglob("*.md"))
    (project / "llms.txt").write_text(
        "# Synthetic docs\n\n"
        + "".join(f"- [Guide]({rel}): Repository guidance\n" for rel in docs),
        encoding="utf-8",
    )
    (project / "README.md").write_text("# Synthetic existing consumer\n", encoding="utf-8")
    (project / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n", encoding="utf-8")


def _artifact_fixture(project: Path) -> None:
    (project / "tools/check_installed.py").write_text(
        '''"""Check the installed protocol resource against a synthetic input."""

import sys
from importlib.resources import files
from pathlib import Path

if files("demo_tool").joinpath("protocol.json").read_bytes() != Path(sys.argv[1]).read_bytes():
    raise SystemExit(4)
''',
        encoding="utf-8",
    )
    stages = project / "stage_contracts"
    stages.mkdir()
    (stages / "test_protocol.py").write_text(
        '''"""Exercise the synthetic product's published protocol."""

import sys
from pathlib import Path

from repo_standard.contract_checks import CliCase, run_cli_case


def test_protocol() -> None:
    """Run the actual installed producer against the product-owned schema."""
    root = Path.cwd()
    run_cli_case(root, [sys.executable, "-I", "-m", "demo_tool"], CliCase(), cwd=root)


def test_future_case() -> None:
    """Collect a planned case for later execution."""
    raise RuntimeError("Planned test must be collected without running")
''',
        encoding="utf-8",
    )


def test_private_forgejo_setuptools_owns_protocol_and_policies_after_update(
    candidate: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _route(candidate, monkeypatch)
    skeleton = tmp_path / "skeleton"
    common = {
        "forge": "forgejo",
        "python_floor": "3.11",
        "python_layout": "src",
        "capabilities": ["windows"],
    }
    _copy(candidate, skeleton, "1.0.0rc14", **common)
    project = tmp_path / "forgejo-consumer"
    _existing_python(project, skeleton)
    _existing_policies(project)
    preserved = {path: (project / path).read_bytes() for path in (*OWNED, "docs/index.md")}
    _copy(
        candidate, project, "1.0.0rc14", **common, adopt_existing=True, repo_owned_files=list(OWNED)
    )
    git(project, "init", "-q", "-b", "main")
    _qualify_forgejo_consumer(project)
    _commit(project, "Adopt candidate in an existing product")
    assert check_drift(project) == []
    _update(candidate, project, "1.0.0rc15")
    for path, content in preserved.items():
        assert (project / path).read_bytes() == content
    cfg = load_config(project)
    assert (cfg.forge, cfg.visibility, cfg.python_floor, cfg.python_layout) == (
        "forgejo",
        "private",
        "3.11",
        "src",
    )
    assert cfg.agents_max_lines == len((project / "AGENTS.md").read_text().splitlines()) == 60
    assert set(load_answers(project)["repo_owned_files"]) == set(OWNED)
    manifest = tomlkit.parse((project / "pyproject.toml").read_text())
    assert manifest["build-system"]["build-backend"] == "setuptools.build_meta"
    assert read_schema(project, ENVELOPE)["$id"] == "urn:fixture:owned-protocol:1"
    assert check_drift(project) == check_agents(project, cfg) == check_links(project, cfg) == []
    (project / ENVELOPE).write_text("{}", encoding="utf-8")
    assert [item.rule for item in check_drift(project)] == ["STD-010.owned-file"]
    (project / ENVELOPE).write_bytes(preserved[ENVELOPE])


def test_ownership_cannot_disable_the_quality_workflow(
    candidate: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _route(candidate, monkeypatch)
    project = tmp_path / "product"
    _copy(candidate, project, "1.0.0rc14")
    recorded = load_answers(project)
    recorded["repo_owned_files"] = [".github/workflows/ci.yml"]
    (project / ".copier-answers.yml").write_text(yaml.safe_dump(recorded), encoding="utf-8")
    assert [item.rule for item in check_drift(project)] == ["STD-001.ownership"]
