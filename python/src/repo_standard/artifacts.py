"""Bind smoke tests to artifacts produced by the current package build."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import asdict, dataclass
from email.parser import BytesParser
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from repo_standard.config import ConfigError, RepoConfig, load_answers
from repo_standard.paths import confined_path, is_link
from repo_standard.repo_files import list_files

RECEIPT = ".repo-standard-build.json"
RECEIPT_VERSION = "repo-standard-build/1"
ARTIFACT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*", re.ASCII)
IMPORT_NAME = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", re.ASCII)
BUILD_OUTPUTS = {"dist", "build", ".venv"}
INSTALLED_CHECK = """
import importlib
import importlib.metadata
import json
from pathlib import Path
import runpy
import sys

name, version, module_name, venv, project, script, *fixtures = sys.argv[1:]
venv = Path(venv).resolve()
project = Path(project).resolve()
if Path(sys.prefix).resolve() != venv or Path.cwd().resolve().is_relative_to(project):
    raise SystemExit("smoke failed to start outside the checkout in the isolated venv")
if any(Path(path).resolve().is_relative_to(project) for path in sys.path):
    raise SystemExit("smoke found the checkout on the isolated import path")
dist = importlib.metadata.distribution(name)
if dist.version != version or not Path(dist.locate_file("")).resolve().is_relative_to(venv):
    raise SystemExit("installed distribution metadata does not match the built wheel")
files = {Path(dist.locate_file(file)).resolve() for file in dist.files or []}
module = importlib.import_module(module_name)
origin = module.__spec__.origin
if origin:
    path = Path(origin).resolve()
    owned = path in files and path.is_relative_to(venv)
else:
    locations = [Path(path).resolve() for path in module.__path__]
    owned = bool(locations) and all(
        location.is_relative_to(venv)
        and any(file.is_relative_to(location) for file in files)
        for location in locations
    )
if not owned:
    raise SystemExit("module is not provided by the wheel installed in the isolated venv")
if script:
    sys.argv = [script, *fixtures]
    runpy.run_path(script, run_name="__main__")
print(json.dumps({"distribution": name, "version": version, "module": module_name}))
"""


@dataclass(frozen=True)
class Artifact:
    """A selected artifact's basename and SHA-256 digest."""

    filename: str
    sha256: str


@dataclass(frozen=True)
class Receipt:
    """Identity and provenance of the artifacts from one build."""

    schema_version: str
    source: str
    name: str
    version: str
    wheel: Artifact
    sdist: Artifact


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _source_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for rel in sorted(set(list_files(root))):
        parts = Path(rel).parts
        if parts[0] in BUILD_OUTPUTS or any(
            part == "__pycache__" or part.endswith(".egg-info") for part in parts
        ):
            continue
        path = root / rel
        state = str(path.readlink()) if is_link(path) else _digest(path)
        digest.update(json.dumps((rel, state)).encode("ascii") + b"\n")
    return digest.hexdigest()


def _project_name(root: Path) -> str:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    name = data.get("project", {}).get("name")
    if not isinstance(name, str) or not ARTIFACT_NAME.fullmatch(name):
        raise ConfigError("build requires project.name in pyproject.toml")
    return name


def _canonical_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _wheel_metadata(wheel: Path) -> tuple[str, str]:
    try:
        with ZipFile(wheel) as archive:
            (metadata,) = (
                name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
            )
            fields = BytesParser().parsebytes(archive.read(metadata), headersonly=True)
    except (BadZipFile, ValueError) as exc:
        raise ConfigError("built wheel lacks valid distribution metadata") from exc
    name, version = fields.get("Name"), fields.get("Version")
    if not name or not version:
        raise ConfigError("built wheel must declare Name and Version")
    return str(name), str(version)


def _run(argv: list[str], cwd: Path, env: dict[str, str] | None = None) -> int:
    return subprocess.run(argv, cwd=cwd, env=env, check=False).returncode  # noqa: S603


def _one_artifact(directory: Path, suffix: str) -> Path:
    matches = list(directory.glob(f"*{suffix}"))
    if len(matches) != 1 or not matches[0].is_file() or is_link(matches[0]):
        raise ConfigError(f"build must produce exactly one {suffix} artifact")
    return matches[0]


def build_python(root: Path) -> int:
    """Build an sdist and wheel in a fresh directory, then record their identity."""
    root = root.resolve()
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    if is_link(dist):
        raise ConfigError("dist must be a directory inside the checkout")
    marker = dist / RECEIPT
    marker.unlink(missing_ok=True)
    source = _source_digest(root)
    with tempfile.TemporaryDirectory(dir=dist) as temp:
        stage = Path(temp)
        if result := _run(["uv", "build", "--python", sys.executable, "--out-dir", temp], root):
            return result
        wheel = _one_artifact(stage, ".whl")
        sdist = _one_artifact(stage, ".tar.gz")
        name, version = _wheel_metadata(wheel)
        if _canonical_name(name) != _canonical_name(_project_name(root)):
            raise ConfigError("built wheel distribution name differs from project.name")
        if source != _source_digest(root):
            raise ConfigError("checkout changed during the package build")
        receipt = Receipt(
            RECEIPT_VERSION,
            source,
            name,
            version,
            Artifact(wheel.name, _digest(wheel)),
            Artifact(sdist.name, _digest(sdist)),
        )
        pending = stage / RECEIPT
        pending.write_text(json.dumps(asdict(receipt), indent=2) + "\n", encoding="utf-8")
        for artifact in (wheel, sdist):
            artifact.replace(dist / artifact.name)
        pending.replace(marker)
    return 0


def _receipt_artifact(dist: Path, value: object, suffix: str) -> Path:
    if not isinstance(value, dict):
        raise ConfigError("invalid artifact in build receipt")
    name, sha256 = value.get("filename"), value.get("sha256")
    if not isinstance(name, str) or not ARTIFACT_NAME.fullmatch(name) or not name.endswith(suffix):
        raise ConfigError("invalid artifact name in build receipt")
    path = dist / name
    if not path.is_file() or is_link(path) or _digest(path) != sha256:
        raise ConfigError(f"selected {suffix} artifact differs from the current build")
    return path


def _read_receipt(root: Path, selected: str | None) -> tuple[Path, str, str, str]:
    marker = confined_path(root, f"dist/{RECEIPT}")
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError("cannot read build receipt; run just build first") from exc
    if not isinstance(data, dict) or data.get("schema_version") != RECEIPT_VERSION:
        raise ConfigError("invalid build receipt; run just build first")
    if data.get("source") != _source_digest(root):
        raise ConfigError("checkout changed since the package build")
    wheel = _receipt_artifact(marker.parent, data.get("wheel"), ".whl")
    _receipt_artifact(marker.parent, data.get("sdist"), ".tar.gz")
    if selected is not None and selected != f"dist/{wheel.name}":
        raise ConfigError("explicit wheel does not match the artifact from the current build")
    name, version = _wheel_metadata(wheel)
    if data.get("name") != name or data.get("version") != version:
        raise ConfigError("wheel metadata differs from the current build")
    return wheel, name, version, str(data["wheel"]["sha256"])


def _installed_check(root: Path, cfg: RepoConfig) -> list[str]:
    smoke = cfg.raw.get("smoke", {})
    if not isinstance(smoke, dict) or set(smoke) - {"script", "fixtures"}:
        raise ConfigError("smoke must declare a script and optional fixture paths")
    script, fixtures = smoke.get("script", ""), smoke.get("fixtures", [])
    if not isinstance(script, str) or not isinstance(fixtures, list) or (fixtures and not script):
        raise ConfigError("smoke fixtures require a declared script")
    if not script:
        return [""]
    if not script.endswith(".py") or any(not isinstance(item, str) for item in fixtures):
        raise ConfigError("smoke requires a Python script and repository-relative fixture paths")
    files = [confined_path(root, item) for item in (script, *fixtures)]
    if any(not item.is_file() for item in files):
        raise ConfigError("smoke script and fixtures must be ordinary files")
    return [str(item) for item in files]


def venv_python(venv: Path, platform: str) -> Path:
    """Return the interpreter path for the requested native venv layout."""
    return venv / ("Scripts/python.exe" if platform == "win32" else "bin/python")


def _locked_binary_policy(root: Path) -> list[str]:
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    packages = lock.get("package", [])
    pinned_git = {
        index
        for index, pkg in enumerate(packages)
        if isinstance(pkg.get("source", {}).get("git"), str)
        and re.search(r"#[a-f0-9]{40}$", pkg["source"]["git"])
    }
    if not pinned_git:
        return ["--no-build"]
    binary_only = {pkg["name"] for index, pkg in enumerate(packages) if index not in pinned_git}
    # Explicit, commit-pinned Git sources have no registry wheel. Keep rc13's support for them.
    # All other locked distributions remain binary-only, including transitive dependencies.
    return [flag for name in sorted(binary_only) for flag in ("--no-build-package", name)]


def _install(root: Path, isolated: Path, wheel: Path, py: Path) -> int:
    env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(py.parent.parent))
    env.pop("VIRTUAL_ENV", None)
    commands = [
        ["uv", "venv", "--python", sys.executable, str(py.parent.parent)],
        [
            "uv",
            "sync",
            "--locked",
            "--no-cache",
            "--no-default-groups",
            "--no-install-project",
            "--no-editable",
            "--python",
            sys.executable,
            *_locked_binary_policy(root),
        ],
        [
            "uv",
            "pip",
            "install",
            "--no-deps",
            "--only-binary",
            ":all:",
            "--python",
            str(py),
            str(wheel),
        ],
        ["uv", "pip", "check", "--python", str(py)],
    ]
    for cwd, command in zip((isolated, root, isolated, isolated), commands, strict=True):
        if result := _run(command, cwd, env):
            return result
    return 0


def smoke_python(root: Path, cfg: RepoConfig, selected: str | None = None) -> int:
    """Install the build's selected wheel and verify the installed artifact under isolation."""
    root = root.resolve()
    wheel, name, version, sha256 = _read_receipt(root, selected)
    module = str(load_answers(root).get("python_import", ""))
    if not IMPORT_NAME.fullmatch(module):
        raise ConfigError("smoke requires a valid python_import Copier answer")
    check = _installed_check(root, cfg)
    with tempfile.TemporaryDirectory() as temp:
        isolated = Path(temp).resolve()
        if isolated.is_relative_to(root):
            raise ConfigError("smoke temporary directory must be outside the checkout")
        py = venv_python(isolated / "venv", sys.platform)
        installed_wheel = isolated / wheel.name
        shutil.copyfile(wheel, installed_wheel)
        if _digest(installed_wheel) != sha256:
            raise ConfigError("build changed while preparing the smoke test")
        if _install(root, isolated, installed_wheel, py):
            return 5
        return _run(
            [
                str(py),
                "-I",
                "-c",
                INSTALLED_CHECK,
                name,
                version,
                module,
                str(py.parent.parent),
                str(root),
                *check,
            ],
            isolated,
        )
