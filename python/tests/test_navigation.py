"""Check Markdown aliases, ADR navigation and declared plan evidence."""

from pathlib import Path

import pytest

from helpers import git
from repo_standard.cli import main
from repo_standard.config import load_config
from repo_standard.docs_check import check_tree, heading_anchors
from repo_standard.navigation import check_navigation

CONFIG = 'schema_version = "repo-standard-config/1"\nprofile = "python"\n'


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    git(root, "add", "--", *files)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    _write(tmp_path, {".repo-standard.toml": CONFIG})
    return tmp_path


def test_anchor_aliases_do_not_claim_code_text_or_renumber_headings(tree: Path) -> None:
    markdown = (
        '<a name="legacy-entry"></a>\n\n'
        '<a id="History-Łódź"></a>\n\n'
        '<span class="anchor" id=repeat></span>\n\n'
        "## Repeat\n\n## Repeat\n\n"
        '`<a id="inline"></a>`\n\n'
        '    <a id="indent"></a>\n\n'
        '~~~html\n<a id="fenced"></a>\n~~~\n\n'
        '<!-- <a id="comment"></a> -->\n\n'
        '\\<a id="escaped"></a>\n'
    )
    assert heading_anchors(markdown) == {"legacy-entry", "History-Łódź", "repeat", "repeat-1"}
    _write(
        tree,
        {
            "docs/history.md": markdown,
            "README.md": (
                "[old](docs/history.md#History-%C5%81%C3%B3d%C5%BA)\n"
                "[new](docs/history.md#repeat-1)\n"
                "[unavailable](docs/history.md#fenced)\n"
            ),
        },
    )
    assert check_tree(tree) == ["README.md:3: broken anchor -> docs/history.md#fenced (missing)"]


def test_forgejo_aliases_match_its_rendered_links(tree: Path) -> None:
    _write(
        tree,
        {
            ".repo-standard.toml": CONFIG + 'forge = "forgejo"\n',
            "README.md": (
                '<a id="user-content-old-name"></a>\n\n'
                '<a id="unprefixed"></a>\n\n'
                "## New name\n\n"
                "[old](#old-name) [new](#new-name) [unprefixed](#unprefixed)\n"
            ),
        },
    )
    assert check_tree(tree, forge="forgejo") == [
        "README.md:7: broken anchor -> #unprefixed (missing)"
    ]


def test_llms_coverage_and_repository_archive_index(tree: Path) -> None:
    _write(
        tree,
        {
            ".repo-standard.toml": CONFIG
            + '[documentation]\narchive_indexes = ["docs/archive/README.md"]\n',
            "docs/help.md": "# Help\n",
            "docs/archive/README.md": "# Archive\n",
            "docs/archive/old.md": "# Old\n",
            "planning/README.md": "# Plans\n",
            "llms.txt": (
                "# Demo\n\n"
                "- [Archive](docs/archive/README.md): history\n"
                "- [Planning](planning/README.md): plans\n"
                "[unused]: docs/help.md\n"
            ),
        },
    )
    findings = check_navigation(tree, load_config(tree))
    assert [(item.rule, item.detail) for item in findings] == [
        ("STD-010.llms-coverage", "docs/help.md")
    ]
    assert main(["docs", "--root", str(tree)]) == 4
    with (tree / "llms.txt").open("a", encoding="utf-8") as file:
        file.write("\n- [Help](docs/help.md): user guidance\n")
    assert main(["docs", "--root", str(tree)]) == 0


def test_adrs_require_unique_numbers_and_actual_index_rows(tree: Path) -> None:
    _write(
        tree,
        {
            "docs/adr/0000-template.md": "# Template\n",
            "docs/adr/0001-first.md": "# First\n",
            "docs/adr/0001-second.md": "# Second\n",
            "docs/adr/unnumbered.md": "# No number\n",
            "docs/adr/README.md": (
                "The [other decision](0001-second.md) appears in prose.\n\n"
                "| ADR | Status |\n| --- | --- |\n"
                "| [0001](0001-first.md) | Accepted |\n"
                "| [0002](0001-first.md) | Proposed |\n"
            ),
        },
    )
    findings = check_navigation(tree, load_config(tree))
    assert {(item.rule, item.path, item.detail) for item in findings} == {
        ("STD-010.adr-number", "docs/adr/0001-second.md", "0001"),
        ("STD-010.adr-number", "docs/adr/unnumbered.md", ""),
        ("STD-010.adr-index", "docs/adr/README.md", ""),
        ("STD-010.adr-index", "docs/adr/README.md", "0001-second.md"),
    }


def test_work_plan_checks_actual_rows_and_declared_evidence(tree: Path) -> None:
    settings = """
[test_tiers]
roots = ["tests"]

[[test_tiers.selections]]
name = "collect-api"
mode = "collect"
selectors = ["tests/test_demo.py"]

[[test_tiers.selections]]
name = "check-api"
mode = "required"
selectors = ["tests/test_demo.py::test_api"]

[documentation.work_plan]
plan = "planning/work.md"
index = "docs/index.md"
plan_headers = ["Task", "Ticket"]
index_headers = ["Key", "Issue"]
evidence_headers = ["State", "Selection"]
paths_header = "Paths"
executed_states = ["Verified"]
collected_states = ["Indexed"]
reference_states = ["Historical", "Planned", "External"]
"""
    header = "| Key | Issue | State | Selection | Paths |\n| --- | --- | --- | --- | --- |\n"
    index = (
        header
        + "| A-1 | #10 | Verified | `check-api` | `tests/test_demo.py` |\n"
        + "| A-2 | #11 | Indexed | `collect-api` | |\n"
        + "| B-1 | #12 | Planned | missing-planned | `tests/not-yet-written.py` |\n"
        + "| B-2 | #13 | Historical | stale | `older/file.py` |\n"
        + "| B-3 | #14 | External | | |\n"
    )
    _write(
        tree,
        {
            ".repo-standard.toml": CONFIG + settings,
            "planning/work.md": (
                "| Task | Ticket |\n| --- | --- |\n"
                "| `A-1` | #10 |\n| `A-2` | #11 |\n| B-1 | #12 |\n| B-2 | #13 |\n| B-3 | #14 |\n"
            ),
            "docs/index.md": index,
            "tests/test_demo.py": "def test_api():\n    pass\n",
        },
    )
    assert check_navigation(tree, load_config(tree)) == []
    _write(
        tree,
        {
            "docs/index.md": index.replace("`check-api`", "`collect-api`")
            .replace("`tests/test_demo.py`", "`tests/../outside.py`")
            .replace("| A-2 | #11 | Indexed | `collect-api` | |", "")
            + "\nThe A-2 task is mentioned here.\n",
        },
    )
    found = check_navigation(tree, load_config(tree))
    assert ("STD-010.work-plan", "A-2") in {(item.rule, item.detail) for item in found}
    assert ("STD-010.work-plan-evidence", "A-1") in {(item.rule, item.detail) for item in found}
    _write(tree, {"docs/index.md": index.replace("`tests/test_demo.py`", "`tests/../outside.py`")})
    assert any(
        "cited path must be inside" in item.message
        for item in check_navigation(tree, load_config(tree))
    )
