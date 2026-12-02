"""STD-030: data files, secrets, local paths and private assets. Reports never echo matched values."""

from __future__ import annotations

import re
import subprocess
import tomllib
from pathlib import Path

from repo_standard.config import RepoConfig
from repo_standard.findings import Finding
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
    }
)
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
TEXT_SUFFIXES = {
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
}
# Documentation placeholders that look like paths or e-mails by construction.
EMAIL_ALLOWED_DOMAINS = ("example.com", "example.org", "example.net")
SCAN_EXEMPT = ("docs/NAMESPACES.md", "python/tests/", "tests/fixtures/")


def _fixture_paths(root: Path) -> set[str]:
    """Return paths registered as exact-byte or provenance fixtures."""
    reg = root / ".standard" / "fixtures.toml"
    if not reg.is_file():
        return set()
    data = tomllib.loads(reg.read_text(encoding="utf-8"))
    return {str(p) for p in data.get("paths", [])}


def staged_files(root: Path) -> dict[str, bytes]:
    """Return index bytes of staged files (not the working tree copy)."""
    names = (
        subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM", "-z"],
            cwd=root,
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .split("\0")
    )
    out: dict[str, bytes] = {}
    for name in filter(None, names):
        out[name] = subprocess.run(
            ["git", "show", f":{name}"], cwd=root, capture_output=True, check=True
        ).stdout
    return out


def _classify(rel: str, size: int) -> Finding | None:
    suffix = Path(rel).suffix.lower()
    if SECRET_NAMES.search(rel):
        return Finding("STD-030.secret-file", rel, "looks like a secret or credentials file")
    if suffix in DATA_SUFFIXES:
        return Finding(
            "STD-030.data-file", rel, f"data file type {suffix}; keep real data outside git"
        )
    if size > MAX_BYTES and Path(rel).name not in ("uv.lock", "Cargo.lock"):
        return Finding("STD-030.large-file", rel, f"larger than {MAX_BYTES} bytes")
    return None


def _scan_text(rel: str, text: str) -> list[Finding]:
    found: list[Finding] = []
    if LOCAL_PATH.search(text):
        found.append(
            Finding(
                "STD-030.local-path", rel, "contains a machine-local absolute path", detail="path"
            )
        )
    for match in EMAIL.finditer(text):
        domain = match.group(0).rsplit("@", 1)[1].lower()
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


def check_data(root: Path, cfg: RepoConfig | None, *, staged: bool = False) -> list[Finding]:
    """Return STD-030 findings for ``root`` (or for the staged index bytes)."""
    findings: list[Finding] = []
    registered = _fixture_paths(root)
    files: dict[str, bytes | None] = (
        dict(staged_files(root)) if staged else dict.fromkeys(list_files(root))
    )
    for rel, blob in files.items():
        if rel in registered:
            continue
        size = len(blob) if blob is not None else (root / rel).stat().st_size
        if (hit := _classify(rel, size)) is not None:
            findings.append(hit)
        if Path(rel).suffix.lower() in TEXT_SUFFIXES and not rel.startswith(SCAN_EXEMPT):
            data = blob if blob is not None else (root / rel).read_bytes()
            findings.extend(_scan_text(rel, data.decode("utf-8", "replace")))
    if cfg is not None and cfg.visibility == "public":
        findings.extend(
            Finding("STD-030.private-asset", rel, "private asset path in a public repository")
            for rel in files
            if rel.startswith(("packs/", "private/"))
        )
    return findings
