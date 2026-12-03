"""STD-030: data files, secrets, local paths and private assets. Reports never echo matched values."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from repo_standard.config import RepoConfig
from repo_standard.findings import Finding
from repo_standard.fixtures import FIXTURE_REGISTRY, Registry, load_registry
from repo_standard.paths import is_link
from repo_standard.repo_files import list_files

MAX_BYTES = 512 * 1024
DATA_SUFFIXES = frozenset(
    {
        ".2dm",
        ".asc",
        ".csv",
        ".dbf",
        ".dwg",
        ".dxf",
        ".e57",
        ".fgb",
        ".gdb",
        ".geojson",
        ".gpkg",
        ".h5",
        ".hdf5",
        ".ifc",
        ".kml",
        ".kmz",
        ".las",
        ".laz",
        ".nc",
        ".parquet",
        ".shp",
        ".shx",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".tif",
        ".tiff",
        ".xlsx",
        ".zip",
        ".dgn",
        ".vtk",
        ".vtu",
        ".xyz",
    }
)
DATABASE_SIDECARS = tuple(
    f"{suffix}-{kind}"
    for suffix in (".gpkg", ".sqlite", ".sqlite3", ".db")
    for kind in ("wal", "shm", "journal")
)
DIRECTORY_FAMILIES = {".gdb", ".zarr"}
SECRET_NAMES = re.compile(
    r"(^|/)(\.env(?!\.(example|sample|template)$)(\..*)?|.*\.pem|.*\.key|credentials.*|id_rsa.*)$"
)
LOCAL_PATH = re.compile(
    # Spell the mount prefix as a regex so the source does not match its own scan.
    r"(/home/[A-Za-z0-9._-]+/|[/]run/media/|/Users/[A-Za-z0-9._-]+/|[A-Za-z]:\\{1,2}Users\\|/mnt/[a-z]/)"
)
EMAIL = re.compile(
    r"(?<![\w.+-])(?!no-?reply@)[\w.+-]+@(?!users\.noreply\.github\.com)(?:[\w-]+\.)+[a-z]{2,}",
    re.I,
)
GIT_SCP_PATH = re.compile(r":[\w~./-]")
TEXT_SUFFIXES = {
    ".csv",
    ".py",
    ".rs",
    ".md",
    ".toml",
    ".yml",
    ".yaml",
    ".json",
    ".txt",
    ".cfg",
    ".sh",
    ".just",
    ".xml",
}
# Documentation placeholders that look like paths or e-mails by construction.
EMAIL_ALLOWED_DOMAINS = ("example.com", "example.org", "example.net")


@dataclass(frozen=True)
class IndexBlob:
    """One regular file or link stored in the Git index."""

    oid: bytes
    size: int
    link: bool


def _git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=root, input=data, capture_output=True, check=True
    ).stdout


def _index(root: Path, *, staged_only: bool) -> dict[str, IndexBlob]:
    try:
        entries = _git(root, "ls-files", "--stage", "-z")
    except (OSError, subprocess.CalledProcessError):
        if staged_only or (root / ".git").exists():
            raise
        return {}  # Standalone trees can still be checked in working-tree mode.
    indexed = []
    for entry in filter(None, entries.split(b"\0")):
        meta, name = entry.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if stage != b"0":
            raise ValueError("unmerged Git index")
        if mode in (b"100644", b"100755", b"120000"):
            indexed.append((os.fsdecode(name), oid, mode == b"120000"))
    if not indexed:
        return {}
    sizes = _git(
        root,
        "cat-file",
        "--batch-check=%(objectsize)",
        data=b"".join(oid + b"\n" for _, oid, _ in indexed),
    )
    return {
        rel: IndexBlob(oid, int(size), link)
        for (rel, oid, link), size in zip(indexed, sizes.splitlines(), strict=True)
    }


def _data_kind(rel: str) -> str:
    path = PurePosixPath(rel)
    suffix = path.suffix.casefold()
    if suffix in DATA_SUFFIXES:
        return suffix
    for sidecar in DATABASE_SIDECARS:
        if path.name.casefold().endswith(sidecar):
            return sidecar
    return next(
        (
            parent.suffix.casefold()
            for parent in path.parents
            if parent.suffix.casefold() in DIRECTORY_FAMILIES
        ),
        "",
    )


def _classify(rel: str, size: int) -> list[Finding]:
    findings: list[Finding] = []
    kind = _data_kind(rel)
    if SECRET_NAMES.search(rel):
        findings.append(
            Finding("STD-030.secret-file", rel, "looks like a secret or credentials file")
        )
    if kind:
        findings.append(
            Finding("STD-030.data-file", rel, f"data file type {kind}; keep real data outside git")
        )
    if size > MAX_BYTES and rel not in ("uv.lock", "Cargo.lock"):
        findings.append(Finding("STD-030.large-file", rel, f"larger than {MAX_BYTES} bytes"))
    return findings


def _scan_text(rel: str, text: str) -> list[Finding]:
    found: list[Finding] = []
    if LOCAL_PATH.search(text):
        found.append(
            Finding(
                "STD-030.local-path", rel, "contains a machine-local absolute path", detail="path"
            )
        )
    for match in EMAIL.finditer(text):
        user, domain = match.group(0).lower().rsplit("@", 1)
        if user == "git" and (
            text[max(0, match.start() - 3) : match.start()] == "://"
            or GIT_SCP_PATH.match(text, match.end())
        ):
            continue
        if not domain.endswith(EMAIL_ALLOWED_DOMAINS):
            found.append(
                Finding(
                    "STD-030.email",
                    rel,
                    "contains an e-mail address other than a noreply address",
                    detail="email",
                )
            )
            break
    return found


def _hits(
    rel: str, size: int, data: bytes | None, registry: Registry, *, public: bool
) -> list[Finding]:
    found = _classify(rel, size)
    rules = registry.legacy.get(rel, set())
    if fixture := registry.verified.get(rel):
        if data is not None and fixture.matches(data):
            rules = set(fixture.rules)
        else:
            rules = set()
            found.append(
                Finding(
                    "STD-030.fixture-provenance",
                    rel,
                    "fixture digest or size does not match its provenance",
                )
            )
    if data is not None:
        found.extend(_scan_text(rel, data.decode("utf-8", "replace")))
    if public and rel.startswith(("packs/", "private/")):
        found.append(
            Finding("STD-030.private-asset", rel, "private asset path in a public repository")
        )
    return [hit for hit in found if hit.rule not in rules]


def _text(rel: str) -> bool:
    return PurePosixPath(rel).suffix.casefold() in TEXT_SUFFIXES or rel in (
        "justfile",
        "just.local",
    )


def _read_blob(root: Path, blob: IndexBlob) -> bytes:
    return _git(root, "cat-file", "blob", blob.oid.decode("ascii"))


def _check_index(root: Path, *, public: bool, staged_only: bool) -> list[Finding]:
    blobs = _index(root, staged_only=staged_only)
    registry_blob = blobs.get(FIXTURE_REGISTRY)
    if registry_blob is not None and registry_blob.link:
        raise ValueError("fixture registry must be a regular file")
    registry = load_registry(_read_blob(root, registry_blob) if registry_blob else b"")
    names = set(blobs)
    if staged_only:
        changed = _git(
            root,
            "diff",
            "--cached",
            "--relative",
            "--no-renames",
            "--name-only",
            "--diff-filter=ACMTUR",
            "-z",
        )
        names &= {os.fsdecode(name) for name in changed.split(b"\0") if name}
    found = list(registry.findings)
    for rel in sorted(names):
        blob = blobs[rel]
        data = (
            _read_blob(root, blob) if blob.link or _text(rel) or rel in registry.verified else None
        )
        found.extend(_hits(rel, blob.size, data, registry, public=public))
    return found


def _check_worktree(root: Path, *, public: bool) -> list[Finding]:
    path = root / FIXTURE_REGISTRY
    if path.exists() and (is_link(path) or not path.parent.resolve().is_relative_to(root)):
        raise ValueError("fixture registry must be a regular file")
    registry = load_registry(path.read_bytes() if path.is_file() else b"")
    found = list(registry.findings)
    for rel in list_files(root):
        path = root / rel
        if not path.parent.resolve().is_relative_to(root):
            raise ValueError("working-tree parent resolves outside the repository")
        size = path.lstat().st_size
        if is_link(path):
            data: bytes | None = os.fsencode(path.readlink())
        else:
            data = path.read_bytes() if _text(rel) or rel in registry.verified else None
        found.extend(_hits(rel, size, data, registry, public=public))
    return found


def check_data(root: Path, cfg: RepoConfig | None, *, staged: bool = False) -> list[Finding]:
    """Scan both Git views by default, or just changed index blobs in a pre-commit hook."""
    public = cfg is not None and cfg.visibility == "public"
    root = root.resolve()
    findings: list[Finding] = []
    try:
        findings.extend(_check_index(root, public=public, staged_only=staged))
        if not staged:
            findings.extend(_check_worktree(root, public=public))
    except (OSError, ValueError, subprocess.CalledProcessError):
        findings.append(
            Finding("STD-030.scan-incomplete", ".", "cannot read the repository data scan inputs")
        )
    return list(dict.fromkeys(findings))
