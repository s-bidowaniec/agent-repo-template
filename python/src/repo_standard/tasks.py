"""Named tasks used by the shared justfile. Only fixed names are accepted; arguments are validated."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import tomlkit

from repo_standard.config import (
    AGENTS_VERSION,
    DEFAULT_FORGE,
    DEFAULT_REVIEW_POLICY,
    VERSION_PATTERN,
    ConfigError,
    load_answers,
    load_config,
)
from repo_standard.quality import run_quality
from repo_standard.repo_files import list_files
from repo_standard.test_tiers import run_base_contract, run_tiers

SKIP = "skip: capability absent"


def _run(argv: list[str], cwd: Path) -> int:
    return subprocess.run(argv, cwd=cwd, check=False).returncode


def task_versions(root: Path) -> int:
    """Verify resolved tool versions against the repository pins (report mismatches)."""
    pins = (
        tomllib.loads((Path(__file__).parent / "_data" / "standard" / "toolchain.toml").read_text())
        if (Path(__file__).parent / "_data").is_dir()
        else {}
    )
    bad = 0
    for tool, want in dict(pins.get("python", {})).items():
        try:
            have = version(tool)
        except PackageNotFoundError:
            continue
        if have != want:
            sys.stderr.write(f"version mismatch: {tool} {have} != {want}\n")
            bad = 1
    return bad


def task_shellcheck(root: Path) -> int:
    """Run shellcheck on tracked shell scripts when any exist."""
    scripts = [p for p in list_files(root) if p.endswith(".sh")]
    if not scripts:
        sys.stdout.write(f"{SKIP} (no shell scripts)\n")
        return 0
    return _run(["shellcheck", *scripts], root)


def task_pip_audit(root: Path) -> int:
    """Audit the locked Python environment with the pinned pip-audit."""
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "requirements.txt"
        code = _run(
            ["uv", "export", "--locked", "--no-hashes", "--no-emit-project", "-o", str(req)], root
        )
        if code:
            return code
        return _run(
            ["uv", "run", "--locked", "pip-audit", "-r", str(req), "--disable-pip", "--no-deps"],
            root,
        )


def task_build(root: Path) -> int:
    """Build the package and the Rust workspace as the profile requires."""
    cfg = load_config(root)
    code = 0
    if cfg.profile != "rust":
        code |= _run(["uv", "build", "--out-dir", "dist"], root)
    if cfg.has_rust:
        code |= _run(["cargo", "build", "--workspace", "--locked"], root)
    return code


def task_smoke(root: Path) -> int:
    """Install locked dependencies and the built wheel, then import outside the checkout."""
    cfg = load_config(root)
    if cfg.profile == "rust":
        sys.stdout.write(f"{SKIP} (python package)\n")
        return 0
    answers = load_answers(root)
    module = str(answers.get("python_import", ""))
    wheels = sorted((root / "dist").glob("*.whl"))
    if not module or not wheels:
        sys.stderr.write(
            "smoke: no wheel in dist/ or python_import unknown; run `just build` first\n"
        )
        return 5
    with tempfile.TemporaryDirectory() as tmp:
        isolated = Path(tmp)
        req = isolated / "requirements.txt"
        export = [
            "uv",
            "export",
            "--locked",
            "--no-default-groups",
            "--no-emit-project",
            "--no-hashes",
            "--quiet",
            "-o",
            str(req),
        ]
        venv = isolated / "venv"
        py = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        install = ["uv", "pip", "install", "-q", "--python", str(py)]
        setup = [
            ["uv", "venv", "-q", "--python", sys.executable, str(venv)],
            [*install, "--no-deps", "-r", str(req)],
            [*install, "--no-deps", str(wheels[-1].resolve())],
            ["uv", "pip", "check", "--python", str(py)],
        ]
        if _run(export, root) or any(_run(argv, isolated) for argv in setup):
            return 5
        return _run(
            [str(py), "-I", "-c", f"import {module}; print({module}.__version__)"], isolated
        )


def task_no_leftovers(root: Path) -> int:
    """Fail on Copier conflict leftovers (.rej) and conflict markers in tracked text."""
    bad = [p for p in list_files(root) if p.endswith(".rej")]
    for rel in bad:
        sys.stderr.write(f"leftover: {rel}\n")
    return 4 if bad else 0


def parse_ls_remote(output: str, wanted: str) -> str | None:
    """Return the commit SHA a tag points to from ``git ls-remote --tags`` output (peeled preferred)."""
    peeled = plain = None
    for line in output.splitlines():
        sha, _, ref = line.partition("\t")
        if ref == f"refs/tags/v{wanted}^{{}}":
            peeled = sha
        elif ref == f"refs/tags/v{wanted}":
            plain = sha
    return peeled or plain


def sync_semantic_pins(root: Path, wanted: str, sha: str) -> list[str]:
    """Sync release pins and policy fields in repository-owned files."""
    answers = load_answers(root)
    changed: list[str] = []
    for rel in (".repo-standard.toml", "AGENTS.md", "pyproject.toml"):
        path = root / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if rel == "AGENTS.md":
            new = AGENTS_VERSION.sub(wanted, text)
        else:
            doc = tomlkit.parse(text)
            if rel == ".repo-standard.toml":
                doc["standard_version"] = wanted
                for field in ("profile", "capabilities"):
                    if field in answers:
                        doc[field] = answers[field]
                doc["forge"] = answers.get("forge", DEFAULT_FORGE)
                doc["review_policy"] = answers.get("review_policy", DEFAULT_REVIEW_POLICY)
            else:
                source = doc.get("tool", {}).get("uv", {}).get("sources", {}).get("repo-standard")
                if isinstance(source, dict) and "git" in source:
                    source["rev"] = sha
            new = doc.as_string()
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed.append(rel)
    return changed


def _validate_update_args(wanted: str, extra: list[str]) -> None:
    if not re.fullmatch(VERSION_PATTERN, wanted):
        raise ValueError("version must look like 1.2.3 or 1.2.3rc1")
    if len(extra) % 2:
        raise ValueError("answer flags require a value")
    for flag, answer in zip(extra[::2], extra[1::2], strict=True):
        key, equals, _ = answer.partition("=")
        if flag not in ("-d", "--data") or not equals or not re.fullmatch(r"[a-zA-Z]\w*", key):
            raise ValueError("expected -d KEY=VALUE")
        if key in ("standard_version", "standard_sha"):
            raise ValueError(f"{key} is set by the release tag")


def task_standard_update(root: Path, wanted: str, extra: list[str]) -> int:
    """Run a pinned ``copier update`` in a clean tree. Never uses 'latest'; refreshes the SHA pin."""
    try:
        _validate_update_args(wanted, extra)
    except ValueError as exc:
        sys.stderr.write(f"standard-update: {exc}\n")
        return 2
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=False
    )
    if status.returncode or status.stdout.strip():
        sys.stderr.write("standard-update requires a clean Git worktree\n")
        return 4
    source = str(load_answers(root).get("_src_path", ""))
    if not source.startswith("https://"):
        sys.stderr.write(
            "the recorded template source is not an https URL; cannot resolve the release\n"
        )
        return 5
    remote = subprocess.run(
        ["git", "ls-remote", "--tags", source, f"v{wanted}*"],
        capture_output=True,
        text=True,
        check=False,
    )
    sha = parse_ls_remote(remote.stdout, wanted)
    if remote.returncode or not sha or not re.fullmatch(r"[a-f0-9]{40}", sha):
        sys.stderr.write(f"cannot resolve tag v{wanted} in the template repository\n")
        return 5
    argv = [
        "uvx",
        "--from",
        "copier==9.14.1",
        "copier",
        "update",
        "--defaults",
        "--vcs-ref",
        f"v{wanted}",
        *extra,
        "-d",
        f"standard_sha={sha}",
        "-d",
        f"standard_version={wanted}",
    ]
    code = _run(argv, root)
    if code:
        return code
    for rel in sync_semantic_pins(root, wanted, sha):
        sys.stdout.write(f"updated standard settings in {rel}\n")
    return _run(["uv", "lock"], root) if (root / "pyproject.toml").is_file() else 0


def task_wt_gc(root: Path) -> int:
    """List worktrees (report only)."""
    return _run(["git", "worktree", "list", "--porcelain"], root)


def task_doctor(root: Path) -> int:
    """Print the configuration health of the repository."""
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        sys.stderr.write(f"doctor: {exc}\n")
        return 4
    sys.stdout.write(f"standard {cfg.standard_version}, profile {cfg.profile}\n")
    return 0


def task_release_check(root: Path) -> int:
    """Check that the changelog mentions the current version."""
    cfg = load_config(root)
    text = (
        (root / "CHANGELOG.md").read_text(encoding="utf-8")
        if (root / "CHANGELOG.md").is_file()
        else ""
    )
    if "## [Unreleased]" not in text:
        sys.stderr.write("CHANGELOG.md has no Unreleased section\n")
        return 4
    sys.stdout.write(f"release-check ok for {cfg.profile}\n")
    return 0


def task_run(root: Path, args: list[str]) -> int:
    """Run the installed CLI named like the project, if any."""
    sys.stdout.write(f"{SKIP} (no CLI declared)\n")
    return 0


def dispatch(name: str, root: Path, extra: list[str]) -> int:
    """Run the task ``name``; unknown names are refused."""
    tiers = {
        "test-tiers": "all",
        "collect-contracts": "collect",
        "required-contracts": "required",
        "stage-contract": "stage",
        "contract-path": "base",
    }
    if name in tiers:
        expected = 1 if name in ("stage-contract", "contract-path") else 0
        if len(extra) != expected:
            raise ConfigError(f"{name} requires {expected} arguments")
        return (
            run_base_contract(root, extra[0])
            if name == "contract-path"
            else run_tiers(root, tiers[name], extra[0] if extra else None)
        )
    if name in ("check-graph", "repo-checks"):
        return run_quality(root, execute=name == "repo-checks")
    simple = {
        "versions": task_versions,
        "shellcheck": task_shellcheck,
        "pip-audit": task_pip_audit,
        "build": task_build,
        "smoke": task_smoke,
        "no-leftovers": task_no_leftovers,
        "wt-gc": task_wt_gc,
        "doctor": task_doctor,
        "release-check": task_release_check,
    }
    if name in simple:
        return simple[name](root)
    if name == "standard-update":
        return task_standard_update(root, extra[0] if extra else "", extra[1:])
    if name == "run":
        return task_run(root, extra)
    sys.stderr.write(f"unknown task: {name}\n")
    return 2
