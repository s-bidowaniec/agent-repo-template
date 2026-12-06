"""Check tracked documentation indexes and declared work-plan evidence."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from repo_standard.config import ConfigError, RepoConfig
from repo_standard.docs_check import iter_links, local_target, tracked_paths, visible_markdown
from repo_standard.findings import Finding
from repo_standard.paths import confined_path, portable_parts
from repo_standard.test_tiers import load_selections

ADR = re.compile(r"([0-9]{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
BULLET = re.compile(r"^\s*[-+*]\s+")
DIVIDER = re.compile(r":?-{3,}:?")
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
CODE = re.compile(r"`([^`]+)`")


@dataclass(frozen=True)
class Documents:
    """A repository's documentation and its tracked destinations."""

    root: Path
    tracked: set[Path]

    def read(self, rel: str) -> str:
        """Read a tracked document after checking its repository boundary."""
        path = confined_path(self.root, rel)
        if path not in self.tracked or not path.is_file():
            raise ConfigError(f"documentation path must be a tracked file: {rel}")
        return path.read_text(encoding="utf-8")

    def finding(self, kind: str, path: Path, message: str, detail: str = "") -> Finding:
        """Create a stable finding under the documentation family."""
        return Finding(
            f"STD-010.{kind}", path.relative_to(self.root).as_posix(), message, detail=detail
        )

    def targets(self, source: Path, text: str) -> list[Path]:
        """Read explicit tracked link targets in a row or list item."""
        found = []
        for _, name, _ in iter_links(text):
            target = local_target(self.root, source, name) if name else None
            if target is not None and target in self.tracked:
                found.append(target)
        return found


def _cells(line: str) -> list[str]:
    if line.startswith(("    ", "\t")) or line.lstrip().startswith(">"):
        return []
    return [
        cell.strip()
        for cell in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))
    ]


def _table_rows(text: str, required: tuple[str, ...]) -> Iterator[tuple[int, dict[str, str]]]:
    lines = visible_markdown(text).splitlines()
    index = 0
    while index + 1 < len(lines):
        headers, divider = _cells(lines[index]), _cells(lines[index + 1])
        if (
            len(headers) != len(divider)
            or not set(required).issubset(headers)
            or len(set(headers)) != len(headers)
            or not all(DIVIDER.fullmatch(cell) for cell in divider)
        ):
            index += 1
            continue
        index += 2
        while index < len(lines) and "|" in lines[index]:
            cells = _cells(lines[index])
            if len(cells) != len(headers):
                break
            yield index + 1, dict(zip(headers, cells, strict=True))
            index += 1


def _string_list(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ConfigError(f"{field} must be a list of nonempty strings")
    return tuple(value)


def _doc_path(value: object) -> str:
    parts = portable_parts(value)
    if not parts[-1].endswith(".md"):
        raise ConfigError("documentation settings must name Markdown files")
    return "/".join(parts)


def _check_llms(docs: Documents, settings: dict[str, Any]) -> list[Finding]:
    llms = docs.root / "llms.txt"
    if not llms.exists() and llms not in docs.tracked:
        return []  # Required-file checking owns missing llms.txt.
    covered = {
        target
        for line in visible_markdown(docs.read("llms.txt")).splitlines()
        if BULLET.match(line)
        for target in docs.targets(llms, line)
    }
    indexes = _string_list(settings.get("llms_indexes", []), "llms_indexes")
    archives = _string_list(settings.get("archive_indexes", []), "archive_indexes")
    archive_paths = {docs.root / _doc_path(item) for item in archives}
    for path in archive_paths:
        docs.read(path.relative_to(docs.root).as_posix())
        if not path.parent.is_relative_to(docs.root / "docs") or path.parent == docs.root / "docs":
            raise ConfigError("an archive index must be in a subdirectory under docs/")
    candidates = {
        path
        for path in docs.tracked
        if path.suffix.lower() == ".md"
        and path.is_relative_to(docs.root / "docs")
        and path != docs.root / "docs/parallel-work.md"
        and (
            path in archive_paths
            or not any(path.is_relative_to(item.parent) for item in archive_paths)
        )
    }
    plan_index = docs.root / "planning/README.md"
    candidates |= {docs.root / _doc_path(item) for item in indexes}
    candidates |= {plan_index} & docs.tracked
    return [
        docs.finding("llms-coverage", llms, f"missing navigation link to {rel}", rel)
        for path in sorted(candidates - covered)
        for rel in (path.relative_to(docs.root).as_posix(),)
    ]


def _adr_files(docs: Documents, index: Path) -> tuple[dict[Path, str], list[Finding]]:
    files: dict[Path, str] = {}
    seen: set[str] = set()
    findings: list[Finding] = []
    for path in sorted(docs.tracked):
        if path.parent != index.parent or path.suffix.lower() != ".md" or path == index:
            continue
        if path.name == "0000-template.md":
            continue
        match = ADR.fullmatch(path.name)
        if not match or match[1] == "0000":
            findings.append(docs.finding("adr-number", path, "expected NNNN-short-title.md"))
            continue
        number = match[1]
        if number in seen:
            findings.append(docs.finding("adr-number", path, "duplicate ADR number", number))
        seen.add(number)
        files[path] = number
    return files, findings


def _check_adrs(docs: Documents, settings: dict[str, Any]) -> list[Finding]:
    rel = _doc_path(settings.get("adr_index", "docs/adr/README.md"))
    index = docs.root / rel
    files, findings = _adr_files(docs, index)
    if index not in docs.tracked and not files and "adr_index" not in settings:
        return findings
    key = settings.get("adr_number_header", "ADR")
    if not isinstance(key, str) or not key:
        raise ConfigError("adr_number_header must be a nonempty string")
    listed: set[Path] = set()
    for line, row in _table_rows(docs.read(rel), (key,)):
        label = row[key]
        targets = docs.targets(index, label)
        match = re.match(r"\[(?:ADR )?([0-9]{4})\]", label)
        if len(targets) != 1 or not match or files.get(targets[0]) != match[1]:
            findings.append(
                docs.finding("adr-index", index, f"line {line} needs a matching numbered ADR")
            )
        elif targets[0] in listed:
            findings.append(docs.finding("adr-index", index, f"line {line} repeats an ADR"))
        else:
            listed.add(targets[0])
    for path in sorted(files.keys() - listed):
        findings.append(
            docs.finding("adr-index", index, f"missing ADR in index table: {path.name}", path.name)
        )
    return findings


@dataclass(frozen=True)
class WorkPlan:
    """Declared table columns for a plan and its navigation index."""

    plan: str
    index: str
    plan_headers: tuple[str, ...]
    index_headers: tuple[str, ...]
    evidence: tuple[str, ...]
    paths_header: str
    executed: tuple[str, ...]
    collected: tuple[str, ...]
    references: tuple[str, ...]


def _work_plan(value: object) -> WorkPlan:
    fields = {
        "plan",
        "index",
        "plan_headers",
        "index_headers",
        "evidence_headers",
        "paths_header",
        "executed_states",
        "collected_states",
        "reference_states",
    }
    if not isinstance(value, dict) or set(value) - fields:
        raise ConfigError("invalid documentation.work_plan table")
    plan_headers = _string_list(value.get("plan_headers", ["Key", "Issue"]), "plan_headers")
    index_headers = _string_list(value.get("index_headers", ["Key", "Issue"]), "index_headers")
    evidence = _string_list(value.get("evidence_headers", []), "evidence_headers")
    paths = value.get("paths_header", "")
    if (
        not plan_headers
        or not index_headers
        or len(evidence) not in (0, 2)
        or not isinstance(paths, str)
    ):
        raise ConfigError(
            "work-plan tables require key headers and optionally two evidence headers"
        )
    executed = _string_list(
        value.get("executed_states", ["executed-local", "executed-ci"]), "executed_states"
    )
    collected = _string_list(value.get("collected_states", ["collected"]), "collected_states")
    references = _string_list(
        value.get("reference_states", ["historical", "planned", "external"]), "reference_states"
    )
    states = (*executed, *collected, *references)
    if len(set(states)) != len(states):
        raise ConfigError("work-plan evidence states must be distinct")
    return WorkPlan(
        _doc_path(value.get("plan")),
        _doc_path(value.get("index")),
        plan_headers,
        index_headers,
        evidence,
        paths,
        executed,
        collected,
        references,
    )


def _key_rows(text: str, required: tuple[str, ...]) -> Iterator[tuple[int, str, dict[str, str]]]:
    for line, row in _table_rows(text, required):
        yield line, row[required[0]].strip("`"), row


def _indexed_keys(
    docs: Documents, path: str, rows: list[tuple[int, str, dict[str, str]]]
) -> tuple[set[str], list[Finding]]:
    keys: set[str] = set()
    findings: list[Finding] = []
    for line, key, _ in rows:
        if not KEY.fullmatch(key) or key in keys:
            findings.append(
                docs.finding(
                    "work-plan", docs.root / path, f"invalid or duplicate key on line {line}"
                )
            )
        keys.add(key)
    if not rows:
        findings.append(docs.finding("work-plan", docs.root / path, "no matching task rows"))
    return keys, findings


def _evidence_issue(
    docs: Documents,
    plan: WorkPlan,
    row: dict[str, str],
    selections: dict[str, str],
) -> str:
    if plan.evidence:
        state = row[plan.evidence[0]].strip("`")
        if state in plan.references:
            return ""
        names = [name.strip().strip("`") for name in row[plan.evidence[1]].split(",")]
        modes = {"required", "stage"} if state in plan.executed else {"collect"}
        if state not in (*plan.executed, *plan.collected) or any(
            selections.get(name) not in modes for name in names
        ):
            return "evidence state requires a matching declared selection"
    if plan.paths_header:
        for value in CODE.findall(row[plan.paths_header]):
            try:
                target = confined_path(docs.root, value)
            except ConfigError:
                return "cited path must be inside the repository"
            if target not in docs.tracked and not any(
                path.is_relative_to(target) for path in docs.tracked
            ):
                return "cited path must be tracked"
    return ""


def _check_work_plan(docs: Documents, cfg: RepoConfig, value: object) -> list[Finding]:
    plan = _work_plan(value)
    headers = (*plan.index_headers, *plan.evidence)
    if plan.paths_header:
        headers += (plan.paths_header,)
    rows = list(_key_rows(docs.read(plan.index), headers))
    indexed, findings = _indexed_keys(docs, plan.index, rows)
    expected, plan_findings = _indexed_keys(
        docs, plan.plan, list(_key_rows(docs.read(plan.plan), plan.plan_headers))
    )
    index = docs.root / plan.index
    findings.extend(plan_findings)
    for key in sorted(expected - indexed):
        findings.append(docs.finding("work-plan", index, f"missing task row: {key}", key))
    for key in sorted(indexed - expected):
        findings.append(
            docs.finding("work-plan", index, f"task row is absent from the plan: {key}", key)
        )
    selections = (
        {name: entry.mode for name, entry in load_selections(docs.root, cfg).items()}
        if plan.evidence
        else {}
    )
    for line, key, row in rows:
        if issue := _evidence_issue(docs, plan, row, selections):
            findings.append(docs.finding("work-plan-evidence", index, f"line {line}: {issue}", key))
    return findings


def check_navigation(root: Path, cfg: RepoConfig) -> list[Finding]:
    """Check llms coverage, the ADR index and optional work-plan evidence."""
    root = root.resolve()
    settings = cfg.raw.get("documentation", {})
    fields = {"adr_index", "adr_number_header", "archive_indexes", "llms_indexes", "work_plan"}
    if not isinstance(settings, dict) or set(settings) - fields:
        return [
            Finding(
                "STD-010.docs-navigation", ".repo-standard.toml", "invalid documentation settings"
            )
        ]
    try:
        docs = Documents(root, tracked_paths(root))
        found = (
            []
            if cfg.generated_aggregates
            else _check_llms(docs, settings) + _check_adrs(docs, settings)
        )
        if "work_plan" in settings:
            found.extend(_check_work_plan(docs, cfg, settings["work_plan"]))
    except (OSError, UnicodeError, subprocess.CalledProcessError, ConfigError) as exc:
        return [Finding("STD-010.docs-navigation", ".repo-standard.toml", str(exc))]
    return found
