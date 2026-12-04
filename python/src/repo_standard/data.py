"""STD-030: data files, secrets, local paths and private assets. Reports never echo matched values."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from repo_standard.config import RepoConfig
from repo_standard.data_content import SAMPLE_BYTES, data_signature, sample_text, text_content
from repo_standard.findings import Finding
from repo_standard.fixtures import FIXTURE_REGISTRY, Registry, load_registry
from repo_standard.paths import is_link
from repo_standard.repo_files import list_files

MAX_BYTES = 512 * 1024
DATA_SUFFIXES = frozenset(
    {
        ".2dm",
        ".7z",
        ".asc",
        ".blend",
        ".cpg",
        ".csv",
        ".dat",
        ".dbf",
        ".dwg",
        ".dxf",
        ".ecw",
        ".e57",
        ".fgb",
        ".gdb",
        ".geojson",
        ".gpkg",
        ".h5",
        ".hdf",
        ".hdf5",
        ".ifc",
        ".img",
        ".jgw",
        ".jp2",
        ".kml",
        ".kmz",
        ".las",
        ".laz",
        ".map",
        ".nc",
        ".obj",
        ".parquet",
        ".pgw",
        ".ply",
        ".prj",
        ".pts",
        ".qix",
        ".rar",
        ".sbn",
        ".sbx",
        ".shp",
        ".shx",
        ".sms",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".stl",
        ".tfw",
        ".tif",
        ".tiff",
        ".vrt",
        ".xls",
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
PROJECT_DIRECTORY_WORDS = {
    "data",
    "daten",
    "ergebnisse",
    "project",
    "projects",
    "projekt",
    "projekte",
    "projekty",
    "results",
}
DENYLIST_ENV = "REPO_STANDARD_DATA_DENYLIST"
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


@dataclass(frozen=True)
class FileContent:
    """Data from one Git view, possibly sampled or a symbolic link target."""

    size: int
    data: bytes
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
    if suffix == ".pdf" and any(
        PROJECT_DIRECTORY_WORDS.intersection(re.split(r"[-_. ]+", part.casefold()))
        for part in path.parts[:-1]
    ):
        return "project PDF"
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


def _classify(rel: str, size: int, kind: str) -> list[Finding]:
    findings: list[Finding] = []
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


def _load_denylist(root: Path) -> tuple[re.Pattern[str], ...]:
    configured = os.environ.get(DENYLIST_ENV)
    if not configured:
        return ()
    path = (root / configured).resolve()
    if path.is_relative_to(root) or not path.is_file():
        raise ValueError("denylist must be an external file")
    return tuple(
        re.compile(line, re.IGNORECASE)
        for raw in path.read_text(encoding="utf-8-sig").splitlines()
        if (line := raw.strip()) and not line.startswith("#")
    )


def _apply_denylist(
    rel: str, data: bytes, patterns: tuple[re.Pattern[str], ...], found: list[Finding]
) -> list[Finding]:
    if not patterns:
        return found
    if any(pattern.search(rel) for pattern in patterns):
        locator = hashlib.sha256(os.fsencode(rel)).hexdigest()[:16]
        redacted = f"[redacted path {locator}]"
        return [
            *(replace(hit, path=redacted) for hit in found),
            Finding("STD-030.denylist", redacted, "file path matches the external denylist"),
        ]
    text = text_content(data)
    if text is not None and any(
        pattern.search(line) for line in text.splitlines() for pattern in patterns
    ):
        found.append(Finding("STD-030.denylist", rel, "file content matches the external denylist"))
    return found


def _hits(
    rel: str,
    content: FileContent,
    registry: Registry,
    patterns: tuple[re.Pattern[str], ...],
    *,
    public: bool,
) -> list[Finding]:
    size, data, link = content.size, content.data, content.link
    kind = _data_kind(rel)
    found = _classify(rel, size, kind)
    rules = registry.legacy.get(rel, set())
    if fixture := registry.verified.get(rel):
        if not link and fixture.matches(data):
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
    if link or _text(rel) or fixture:
        found.extend(_scan_text(rel, data.decode("utf-8", "replace")))
    if not link and not kind:
        sample = sample_text(data, size)
        if sample is not None and (signature := data_signature(sample)):
            found.append(Finding("STD-030.data-file", rel, f"content resembles {signature}"))
    if public and rel.startswith(("packs/", "private/")):
        found.append(
            Finding("STD-030.private-asset", rel, "private asset path in a public repository")
        )
    return _apply_denylist(rel, data, patterns, [hit for hit in found if hit.rule not in rules])


def _text(rel: str) -> bool:
    return PurePosixPath(rel).suffix.casefold() in TEXT_SUFFIXES or rel in (
        "justfile",
        "just.local",
    )


def _read_blob(root: Path, blob: IndexBlob, *, full: bool = True) -> bytes:
    args = ("cat-file", "blob", blob.oid.decode("ascii"))
    if full or blob.size <= SAMPLE_BYTES:
        return _git(root, *args)
    with subprocess.Popen(
        ["git", *args], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:
        if process.stdout is None:
            raise OSError("cannot read Git blob sample")
        sample = process.stdout.read(SAMPLE_BYTES)
        process.stdout.close()
    if len(sample) != SAMPLE_BYTES:
        raise ValueError("incomplete Git blob sample")
    return sample


def _check_index(
    root: Path, patterns: tuple[re.Pattern[str], ...], *, public: bool, staged_only: bool
) -> list[Finding]:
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
        full = blob.link or _text(rel) or rel in registry.verified or bool(patterns)
        data = _read_blob(root, blob, full=full)
        found.extend(
            _hits(rel, FileContent(blob.size, data, blob.link), registry, patterns, public=public)
        )
    return found


def _check_worktree(
    root: Path, patterns: tuple[re.Pattern[str], ...], *, public: bool
) -> list[Finding]:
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
        link = is_link(path)
        if link:
            data = os.fsencode(path.readlink())
        else:
            with path.open("rb") as stream:
                full = _text(rel) or rel in registry.verified or bool(patterns)
                data = stream.read() if full else stream.read(SAMPLE_BYTES)
        found.extend(_hits(rel, FileContent(size, data, link), registry, patterns, public=public))
    return found


def check_data(root: Path, cfg: RepoConfig | None, *, staged: bool = False) -> list[Finding]:
    """Scan both Git views by default, or just changed index blobs in a pre-commit hook."""
    public = cfg is not None and cfg.visibility == "public"
    root = root.resolve()
    findings: list[Finding] = []
    try:
        patterns = _load_denylist(root)
        findings.extend(_check_index(root, patterns, public=public, staged_only=staged))
        if not staged:
            findings.extend(_check_worktree(root, patterns, public=public))
    except (OSError, ValueError, re.error, subprocess.CalledProcessError):
        findings.append(
            Finding("STD-030.scan-incomplete", ".", "cannot read the repository data scan inputs")
        )
    return list(dict.fromkeys(findings))
