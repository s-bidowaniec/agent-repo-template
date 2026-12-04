"""Exercise project data detection with synthetic bytes and Git snapshots."""

from hashlib import sha256
from pathlib import Path

import pytest

from helpers import git
from repo_standard.data import DENYLIST_ENV, check_data
from repo_standard.data_content import SAMPLE_BYTES


def _write(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _scan_paths(root: Path, *, staged: bool = False) -> set[str]:
    return {f.path for f in check_data(root, None, staged=staged) if f.rule == "STD-030.data-file"}


def test_paths_and_legacy_data_formats(tmp_path: Path) -> None:
    expected = {
        "sample.PRJ",
        "nested/sample.MAP",
        "sample.tfw",
        "sample.sbx",
        "sample.csv",
        "sample.xlsx",
        "Project-Example/notes/figure.PDF",
        "docs/Projekte/nested/figure.pdf",
        "out/results/section.pdf",
    }
    for rel in expected | {"docs/figure.pdf", "docs/projector/figure.pdf", "docs/results.txt"}:
        _write(tmp_path, rel, b"")
    assert _scan_paths(tmp_path) == expected
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", ".")
    assert _scan_paths(tmp_path, staged=True) == expected


@pytest.mark.parametrize(
    "blob",
    [
        b"\xef\xbb\xbfMESH2D\r\n",
        "# générateur local\nND 1 +0.25 -1e-1 .5\n".encode("cp1252"),
        b"e3t 1 1 2 3 1\n",
        b"E4Q 1 1 2 3 4 1\n",
        b"MESH2D\n" + b"!" * SAMPLE_BYTES,
    ],
)
def test_mesh_uses_content_in_both_git_views(tmp_path: Path, blob: bytes) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    path = _write(tmp_path, "payload", blob)
    assert _scan_paths(tmp_path) == {"payload"}
    git(tmp_path, "add", "payload")
    path.write_bytes(b"ordinary content\n")
    assert _scan_paths(tmp_path, staged=True) == {"payload"}
    assert _scan_paths(tmp_path) == {"payload"}


@pytest.mark.parametrize("delimiter", [" ", ",", ";", "\t"])
def test_coordinate_series_accepts_consistent_numeric_columns(
    tmp_path: Path, delimiter: str
) -> None:
    rows = [delimiter.join((f"+{i}.5", "-.25", "1e-1")) for i in range(8)]
    _write(tmp_path, "payload.txt", ("Header\n\n" + "\n".join(rows) + "\nFooter").encode())
    assert _scan_paths(tmp_path) == {"payload.txt"}
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "payload.txt")
    assert _scan_paths(tmp_path, staged=True) == {"payload.txt"}


def test_content_false_positives(tmp_path: Path) -> None:
    rows = [f"{i} 0" for i in range(8)]
    samples = {
        "short.txt": "\n".join(rows[:7]).encode(),
        "prose.md": "\n".join(["Text", *rows, "More text", "End"]).encode(),
        "table.txt": b"1 2 3 4\n" * 10,
        "scalars.txt": b"1.0\n" * 10,
        "mixed.txt": b"1 2\n1,2\n" * 6,
        "mixed_width.txt": b"1 2\n1 2 3\n" * 6,
        "script.py": b"points = [\n" + b"    (1, 2),\n" * 10 + b"]\n",
        "docs.md": b"MESH2D is a format.\nND is a record.\nE3T 1 2 3\n",
        "blob": b"\0\nMESH2D\n" + b"0.0 0.0\n" * 10,
        "cut_line": b"\n" * (SAMPLE_BYTES - len(b"MESH2D")) + b"MESH2D-description\n",
    }
    for rel, blob in samples.items():
        _write(tmp_path, rel, blob)
    assert check_data(tmp_path, None) == []


@pytest.mark.parametrize("rel", ["sample.csv", "sample.XLSX", "sample.prj", "unlabelled"])
def test_only_verified_data_waivers_apply(tmp_path: Path, rel: str) -> None:
    blob = b"MESH2D\n"
    _write(tmp_path, rel, blob)
    _write(
        tmp_path,
        ".standard/fixtures.toml",
        (f'paths = ["{rel}"]\n[rules_by_path]\n"{rel}" = ["STD-030.data-file"]\n').encode(),
    )
    assert _scan_paths(tmp_path) == {rel}
    entry = (
        f'[[fixtures]]\npath = "{rel}"\nkind = "synthetic"\npurpose = "Test provenance"\n'
        'generator = "Inline test bytes"\nrules = ["STD-030.data-file"]\n'
        f'sha256 = "{sha256(blob).hexdigest()}"\n'
    )
    registry = _write(tmp_path, ".standard/fixtures.toml", (entry + "max_bytes = 1\n").encode())
    assert {f.rule for f in check_data(tmp_path, None)} == {
        "STD-030.data-file",
        "STD-030.fixture-provenance",
    }
    registry.write_text(entry + f"max_bytes = {len(blob)}\n", encoding="utf-8")
    assert check_data(tmp_path, None) == []


def test_external_denylist_uses_staged_bytes_and_redacts_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "repo"
    marker = "FICTIVE_MARKER"
    denylist = _write(tmp_path, "patterns.txt", f"# Demo\n\n^{marker}\n".encode())
    monkeypatch.setenv(DENYLIST_ENV, str(denylist))
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    path = _write(root, "notes.unknown", f"générateur\n{marker.lower()}\n".encode("cp1252"))
    _write(root, f"{marker}.map", b"")
    git(root, "add", ".")
    path.write_text("clean\n", encoding="utf-8")
    findings = check_data(root, None, staged=True)
    assert [item.rule for item in findings].count("STD-030.denylist") == 2
    assert any(item.path == "notes.unknown" for item in findings)
    assert any(item.path.startswith("[redacted path ") for item in findings)
    assert all(marker.lower() not in str(item.as_dict()).lower() for item in findings)
    assert check_data(root, None) == findings


@pytest.mark.parametrize("location", ["internal", "missing", "invalid"])
def test_external_denylist_configuration_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, location: str
) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    if location == "internal":
        denylist = _write(root, "patterns.txt", b"pattern\n")
    elif location == "invalid":
        denylist = _write(tmp_path, "patterns.txt", b"[\n")
    else:
        denylist = tmp_path / "missing.txt"
    monkeypatch.setenv(DENYLIST_ENV, str(denylist))
    findings = check_data(root, None)
    assert [item.rule for item in findings] == ["STD-030.scan-incomplete"]
    assert denylist.name not in str(findings)
