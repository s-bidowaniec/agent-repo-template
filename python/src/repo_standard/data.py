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
}
# Documentation placeholders that look like paths or e-mails by construction.
EMAIL_ALLOWED_DOMAINS = ("example.com", "example.org", "example.net")
SCAN_EXEMPT = ("docs/NAMESPACES.md", "python/tests/")
FIXTURE_REGISTRY = ".standard/fixtures.toml"


def _fixture_rules(root: Path, *, staged: bool) -> dict[str, set[str]]:
    """Load exact-path waivers from the same Git view as the files being scanned."""
    reg = root / FIXTURE_REGISTRY
    if staged:
        run = subprocess.run(
            ["git", "show", f":{FIXTURE_REGISTRY}"], cwd=root, capture_output=True, check=False
        )
        text = run.stdout.decode("utf-8") if run.returncode == 0 else ""
    else:
        text = reg.read_text(encoding="utf-8") if reg.is_file() else ""
    data = tomllib.loads(text)
    rules = {path: {"STD-030.data-file"} for path in data.get("paths", [])}
    for path, codes in data.get("rules_by_path", {}).items():
        if isinstance(codes, list):
            rules.setdefault(path, set()).update(code for code in codes if isinstance(code, str))
    return rules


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


def _classify(rel: str, size: int) -> list[Finding]:
    findings: list[Finding] = []
    suffix = Path(rel).suffix.lower()
    if SECRET_NAMES.search(rel):
        findings.append(
            Finding("STD-030.secret-file", rel, "looks like a secret or credentials file")
        )
    if suffix in DATA_SUFFIXES:
        findings.append(
            Finding(
                "STD-030.data-file", rel, f"data file type {suffix}; keep real data outside git"
            )
        )
    if size > MAX_BYTES and Path(rel).name not in ("uv.lock", "Cargo.lock"):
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


def check_data(root: Path, cfg: RepoConfig | None, *, staged: bool = False) -> list[Finding]:
    """Return STD-030 findings for ``root`` (or for the staged index bytes)."""
    findings: list[Finding] = []
    registered = _fixture_rules(root, staged=staged)
    files: dict[str, bytes | None] = (
        dict(staged_files(root)) if staged else dict.fromkeys(list_files(root))
    )
    for rel, blob in files.items():
        size = len(blob) if blob is not None else (root / rel).stat().st_size
        hits = _classify(rel, size)
        if Path(rel).suffix.lower() in TEXT_SUFFIXES and (
            rel in registered or not rel.startswith(SCAN_EXEMPT)
        ):
            data = blob if blob is not None else (root / rel).read_bytes()
            hits.extend(_scan_text(rel, data.decode("utf-8", "replace")))
        findings.extend(hits)
    if cfg is not None and cfg.visibility == "public":
        findings.extend(
            Finding("STD-030.private-asset", rel, "private asset path in a public repository")
            for rel in files
            if rel.startswith(("packs/", "private/"))
        )
    return [hit for hit in findings if hit.rule not in registered.get(hit.path, ())]
