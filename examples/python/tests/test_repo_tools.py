"""The repository check scripts detect the problems they claim to detect."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _check_docs(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "check_docs.py"), str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_clean_tree_passes(tmp_path: Path) -> None:
    _write(tmp_path, "docs/a.md", "# Title\n\n## Part two\n")
    _write(tmp_path, "README.md", "[a](docs/a.md#part-two)\n")
    _write(tmp_path, "llms.txt", "- [a](docs/a.md)\n")
    result = _check_docs(tmp_path)
    assert result.returncode == 0, result.stderr


def test_broken_link_anchor_and_unlisted_doc_fail(tmp_path: Path) -> None:
    _write(tmp_path, "docs/a.md", "# Title\n")
    _write(tmp_path, "README.md", "[x](missing.md) [y](docs/a.md#nope)\n")
    _write(tmp_path, "llms.txt", "nothing listed\n")
    result = _check_docs(tmp_path)
    assert result.returncode == 2
    assert "broken link missing.md" in result.stderr
    assert "missing anchor #nope" in result.stderr
    assert "not listed: docs/a.md" in result.stderr
