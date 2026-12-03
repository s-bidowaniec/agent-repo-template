"""Reusable assertions for repository-owned public API and runtime tests."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Barrier
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from referencing import Registry

from repo_standard.error_codes import load_error_catalog
from repo_standard.paths import confined_path, is_link

ENVELOPE = "schemas/cli-envelope.v1.schema.json"
LOG_RECORD = "schemas/log-record.v1.schema.json"
DRAFT_2020 = "https://json-schema.org/draft/2020-12/schema"
MIN_PARITY_ENTRY_POINTS = 2


class ContractViolation(AssertionError):
    """A public contract observation did not match its expected behavior."""


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ContractViolation("JSON contains a duplicate key")
    return result


def _invalid_constant(_constant: str) -> None:
    raise ContractViolation("JSON contains a nonfinite number")


def _document(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_invalid_constant)
    except ValueError as exc:
        raise ContractViolation("expected one strict JSON object") from exc
    if not isinstance(value, dict):
        raise ContractViolation("expected a JSON object")
    return value


def read_schema(root: Path, rel: str) -> dict[str, Any]:
    """Read and validate a confined Draft 2020-12 schema."""
    path = confined_path(root, rel)
    schema = _document(path.read_text(encoding="utf-8"))
    schema_id = schema.get("$id")
    if schema.get("$schema") != DRAFT_2020 or not isinstance(schema_id, str) or not schema_id:
        raise ContractViolation("the schema must declare Draft 2020-12 and an ID")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ContractViolation(f"schema fails validation at {exc.json_path}") from exc
    return schema


def _validate(document: dict[str, Any], schema: dict[str, Any]) -> None:
    # An empty registry prevents schema references from fetching remote content.
    try:
        Draft202012Validator(schema, registry=Registry()).validate(document)
    except ValidationError as exc:
        raise ContractViolation(f"output fails {exc.validator} at {exc.json_path}") from exc


def _json_line(raw: bytes) -> dict[str, Any]:
    if not raw.endswith(b"\n") or raw.count(b"\n") != 1 or b"\r" in raw:
        raise ContractViolation("expected one LF-terminated JSON line")
    try:
        return _document(raw.decode("utf-8"))
    except UnicodeError as exc:
        raise ContractViolation("output is not UTF-8") from exc


@dataclass(frozen=True)
class CliCase:
    """Expected wire error and any documented per-occurrence retry override."""

    code: str | None = None
    retryable: bool | None = None
    retry_reason: str = ""


def _check_envelope(root: Path, status: int, envelope: dict[str, Any], case: CliCase) -> None:
    if case.code is None:
        if status != 0 or envelope.get("ok") is not True or envelope.get("error") is not None:
            raise ContractViolation("expected a successful envelope and exit 0")
        return
    catalog = load_error_catalog(root)["codes"]
    expected = catalog.get(case.code)
    error = envelope.get("error")
    if expected is None or not isinstance(error, dict) or error.get("code") != case.code:
        raise ContractViolation(f"expected a catalogued {case.code} error")
    if status != expected["exit"] or envelope.get("ok") is not False:
        raise ContractViolation(f"exit and envelope disagree with catalog entry {case.code}")
    retryable = expected["retryable"] if case.retryable is None else case.retryable
    if retryable != expected["retryable"] and not case.retry_reason.strip():
        raise ContractViolation("a conditional retry override needs an explicit reason")
    if error.get("retryable") is not retryable:
        raise ContractViolation(f"emitted retryability disagrees with case {case.code}")


def run_cli_case(
    root: Path,
    argv: Sequence[str],
    case: CliCase,
    *,
    cwd: Path,
    timeout: float = 30,
) -> dict[str, Any]:
    """Run a real CLI and check its stdout, stderr, catalogued exit and retry semantics."""
    try:
        result = subprocess.run(  # noqa: S603 - callers provide their product entry point as argv.
            argv, cwd=cwd, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ContractViolation("CLI producer failed to run within the test deadline") from exc
    envelope = _json_line(result.stdout)
    _validate(envelope, read_schema(root, ENVELOPE))
    _check_envelope(root, result.returncode, envelope, case)
    if result.stderr:
        schema = read_schema(root, LOG_RECORD)
        for line in result.stderr.splitlines(keepends=True):
            _validate(_json_line(line), schema)
    return envelope


def _stable_envelope(document: dict[str, Any]) -> dict[str, Any]:
    return {
        **document,
        "meta": {key: value for key, value in document["meta"].items() if key != "duration_ms"},
        "error": (
            {
                key: value
                for key, value in document["error"].items()
                if key not in ("message", "hint")
            }
            if document["error"] is not None
            else None
        ),
    }


def assert_cli_parity(
    root: Path,
    entry_points: Sequence[Sequence[str]],
    case: CliCase,
    *,
    cwd: Path,
) -> None:
    """Compare two or more real entry points after validating their individual contracts."""
    observed = [_stable_envelope(run_cli_case(root, argv, case, cwd=cwd)) for argv in entry_points]
    if len(observed) < MIN_PARITY_ENTRY_POINTS or any(
        result != observed[0] for result in observed[1:]
    ):
        raise ContractViolation("CLI entry points do not have equivalent wire results")


def snapshot_tree(root: Path) -> dict[str, tuple[str, str]]:
    """Independently read directory entries and file digests without following links."""
    if not root.exists() and not root.is_symlink():
        return {".": ("missing", "")}
    found: dict[str, tuple[str, str]] = {}
    pending = [root]
    while pending:
        path = pending.pop()
        rel = path.relative_to(root).as_posix()
        if is_link(path):
            found[rel] = ("link", str(path.readlink()))
        elif path.is_dir():
            found[rel] = ("directory", "")
            pending.extend(path.iterdir())
        elif path.is_file():
            with path.open("rb") as stream:
                found[rel] = ("file", hashlib.file_digest(stream, "sha256").hexdigest())
    return found


def assert_refused_without_changes(
    attempt: Callable[[], str],
    expected_code: str,
    roots: Sequence[Path],
) -> None:
    """Require the named refusal and unchanged repository or outside witness trees."""
    before = [snapshot_tree(root) for root in roots]
    if attempt() != expected_code:
        raise ContractViolation(f"expected refusal {expected_code}")
    if before != [snapshot_tree(root) for root in roots]:
        raise ContractViolation("refused operation changed a witness tree")


@dataclass(frozen=True)
class PublicationAttempt:
    """A contender and the bytes its independent reader must recover if it wins."""

    publish: Callable[[], str | None]
    readback: bytes


def assert_exclusive_publication(
    contenders: tuple[PublicationAttempt, PublicationAttempt],
    read_published: Callable[[], bytes],
    *,
    conflict_code: str = "E_OUTPUT_EXISTS",
) -> None:
    """Require one winning writer and independently read its exact published bytes."""
    start = Barrier(2, timeout=30)

    def invoke(attempt: PublicationAttempt) -> str | None:
        start.wait()
        return attempt.publish()

    with ThreadPoolExecutor(max_workers=2) as pool:
        verdicts = list(pool.map(invoke, contenders))
    if verdicts.count(None) != 1 or verdicts.count(conflict_code) != 1:
        raise ContractViolation("expected one published result and one conflict")
    winner = contenders[verdicts.index(None)]
    if read_published() != winner.readback:
        raise ContractViolation("publication readback differs from the winning input")


@dataclass(frozen=True)
class WorkerResult:
    """Observed product outcome and optional native memory readings."""

    disposition: str
    native_exit: int | None
    rss_bytes: tuple[int, ...] = ()


def assert_worker_closed(
    result: WorkerResult,
    expected: WorkerResult,
    *,
    live_descendants: Callable[[], Sequence[int]],
    publication: Path,
) -> None:
    """Require expected supervision evidence, tree closure and no output on refusal."""
    if result.disposition != expected.disposition or result.native_exit != expected.native_exit:
        raise ContractViolation("worker disposition or native exit differs from the expected case")
    if live_descendants():
        raise ContractViolation("worker or descendants survived supervision")
    if expected.rss_bytes and (
        not result.rss_bytes
        or result.rss_bytes != expected.rss_bytes
        or any(value <= 0 for value in result.rss_bytes)
    ):
        raise ContractViolation("worker RSS samples disagree with independent readings")
    if expected.disposition != "success" and (publication.exists() or publication.is_symlink()):
        raise ContractViolation("worker failure exposed a published result")
