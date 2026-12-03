"""Verify combined Git views and content-bound fixture provenance."""

import hashlib
from pathlib import Path

from helpers import git
from repo_standard.data import MAX_BYTES, check_data


def test_combined_scan_uses_index_and_working_tree_size_and_content(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    staged = tmp_path / "staged.md"
    deleted = tmp_path / "deleted.md"
    staged.write_text("/home/" + "sample/private\n" + "x" * MAX_BYTES, encoding="utf-8")
    deleted.write_text("/Users/" + "sample/private\n", encoding="utf-8")
    (tmp_path / "uv.lock").write_text("x" * (MAX_BYTES + 1), encoding="utf-8")
    git(tmp_path, "add", "staged.md", "deleted.md", "uv.lock")
    staged.write_text("# Clean checkout copy\n", encoding="utf-8")
    deleted.unlink()
    (tmp_path / "working.SQLITE3-shm").write_text("demo", encoding="utf-8")
    geodatabase = tmp_path / "EXAMPLE.GDB"
    geodatabase.mkdir()
    (geodatabase / "notes.md").touch()
    assert {(item.rule, item.path) for item in check_data(tmp_path, None)} == {
        ("STD-030.large-file", "staged.md"),
        ("STD-030.local-path", "staged.md"),
        ("STD-030.local-path", "deleted.md"),
        ("STD-030.data-file", "working.SQLITE3-shm"),
        ("STD-030.data-file", "EXAMPLE.GDB/notes.md"),
    }


def test_verified_fixture_waives_only_declared_findings_for_reviewed_bytes(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main")
    fixture = tmp_path / "sample.gpkg-wal"
    blob = b"synthetic fixture"
    fixture.write_bytes(blob)
    registry = tmp_path / ".standard/fixtures.toml"
    registry.parent.mkdir()
    registry.write_text(
        '[[fixtures]]\npath = "sample.gpkg-wal"\nkind = "synthetic"\n'
        'generator = "Inline test bytes"\npurpose = "Exercise compound suffix parsing"\n'
        f'sha256 = "{hashlib.sha256(blob).hexdigest()}"\nmax_bytes = {len(blob)}\n'
        'rules = ["STD-030.data-file"]\n',
        encoding="utf-8",
    )
    git(tmp_path, "add", "sample.gpkg-wal", ".standard/fixtures.toml")
    assert check_data(tmp_path, None) == []
    fixture.write_bytes(b"changed")
    assert check_data(tmp_path, None, staged=True) == []
    assert {item.rule for item in check_data(tmp_path, None)} == {
        "STD-030.data-file",
        "STD-030.fixture-provenance",
    }
    git(tmp_path, "add", "sample.gpkg-wal")
    assert any(
        item.rule == "STD-030.fixture-provenance"
        for item in check_data(tmp_path, None, staged=True)
    )


def test_fixture_registry_cannot_exempt_secret_names(tmp_path: Path) -> None:
    (tmp_path / "sample.key").touch()
    registry = tmp_path / ".standard/fixtures.toml"
    registry.parent.mkdir()
    registry.write_text(
        '[rules_by_path]\n"sample.key" = ["STD-030.secret-file"]\n', encoding="utf-8"
    )
    assert [item.rule for item in check_data(tmp_path, None)] == ["STD-030.secret-file"]
