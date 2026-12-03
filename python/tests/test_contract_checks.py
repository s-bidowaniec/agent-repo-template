"""Portable synthetic CLI, publication and supervisor test vectors."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT
from repo_standard.config import ConfigError
from repo_standard.contract_checks import (
    CliCase,
    ContractViolation,
    PublicationAttempt,
    WorkerResult,
    assert_cli_parity,
    assert_exclusive_publication,
    assert_refused_without_changes,
    assert_worker_closed,
    run_cli_case,
)
from repo_standard.paths import confined_path

EMITTER = """
import json
import sys

cases = {
    "argument": (2, "E_PARAM", False),
    "stale": (3, "E_FIXTURE_STALE", False),
    "policy": (4, "E_POLICY", False),
    "intermittent": (5, "E_DEPENDENCY", True),
    "missing": (5, "E_DEPENDENCY", False),
    "wrong-exit": (3, "E_PARAM", False),
    "unknown": (5, "E_FIXTURE_UNKNOWN", False),
}
case = sys.argv[1]
malformed = {
    "duplicate": b'{"ok":true,"ok":true}\\n',
    "nonfinite": b'{"value":NaN}\\n',
    "contaminated": b'worker output\\n{}\\n',
    "invalid-utf8": bytes([255]) + b'\\n',
}
if case in malformed:
    sys.stdout.buffer.write(malformed[case])
    sys.exit(0)
status, code, retryable = cases.get(case, (0, None, False))
doc = {
    "ok": code is None,
    "data": {"text": "synthetic å"} if code is None else None,
    "error": (
        None if code is None else
        {"code": code, "retryable": retryable, "message": "Synthetic result", "hint": ""}
    ),
    "meta": {"duration_ms": 1 if len(sys.argv) > 2 else 0, "truncated": False},
}
sys.stdout.buffer.write((json.dumps(doc, ensure_ascii=False) + "\\n").encode("utf-8"))
if case == "bad-stderr":
    sys.stderr.write("worker debug text\\n")
sys.exit(status)
"""


@pytest.fixture
def protocol(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "template/schemas", tmp_path / "schemas")
    (tmp_path / "schemas/error-codes.local.json").write_text(
        '{"schema_version":"error-codes/1","codes":{"E_FIXTURE_STALE":'
        '{"exit":3,"retryable":false,"meaning":"Synthetic state is stale."}}}',
        encoding="utf-8",
    )
    (tmp_path / "emit.py").write_text(EMITTER, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    ("name", "case"),
    [
        ("ok", CliCase()),
        ("argument", CliCase("E_PARAM")),
        ("stale", CliCase("E_FIXTURE_STALE")),
        ("policy", CliCase("E_POLICY")),
        ("intermittent", CliCase("E_DEPENDENCY")),
        ("missing", CliCase("E_DEPENDENCY", False, "Required program is missing")),
    ],
)
def test_wire_schema_exit_and_retry_parity(protocol: Path, name: str, case: CliCase) -> None:
    argv = [sys.executable, "-I", str(protocol / "emit.py"), name]
    assert_cli_parity(protocol, [argv, [*argv, "alternate"]], case, cwd=protocol)


@pytest.mark.parametrize(
    ("name", "case", "problem"),
    [
        ("duplicate", CliCase(), "duplicate key"),
        ("nonfinite", CliCase(), "nonfinite number"),
        ("contaminated", CliCase(), "one LF-terminated"),
        ("invalid-utf8", CliCase(), "not UTF-8"),
        ("bad-stderr", CliCase(), "strict JSON"),
        ("unknown", CliCase("E_FIXTURE_UNKNOWN"), "catalogued"),
        ("wrong-exit", CliCase("E_PARAM"), "exit and envelope"),
        ("missing", CliCase("E_DEPENDENCY", False), "explicit reason"),
    ],
)
def test_wire_evidence_refuses_invalid_or_unmapped_results(
    protocol: Path, name: str, case: CliCase, problem: str
) -> None:
    with pytest.raises(ContractViolation, match=problem):
        run_cli_case(
            protocol, [sys.executable, "-I", str(protocol / "emit.py"), name], case, cwd=protocol
        )


def test_path_refusal_leaves_an_outside_witness_and_prior_output(tmp_path: Path) -> None:
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "old.txt").write_text("prior delivery", encoding="utf-8")
    (outside / "sentinel.txt").write_text("outside witness", encoding="utf-8")

    def attempt(target: str) -> str:
        try:
            confined_path(root, target).read_text(encoding="utf-8")
        except ConfigError:
            return "E_PATH_TRAVERSAL"
        return "unexpected read"

    assert_refused_without_changes(
        lambda: attempt("../outside/sentinel.txt"), "E_PATH_TRAVERSAL", [root, outside]
    )
    try:
        (root / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlink creation requires Windows privilege or developer mode")
    assert_refused_without_changes(
        lambda: attempt("link/sentinel.txt"), "E_PATH_TRAVERSAL", [root, outside]
    )


def test_publication_competition_and_occupied_destination(tmp_path: Path) -> None:
    destination = tmp_path / "published.txt"

    def contender(filename: str, data: bytes) -> PublicationAttempt:
        staging = tmp_path / filename
        staging.write_bytes(data)

        def publish() -> str | None:
            try:
                os.link(staging, destination)
            except FileExistsError:
                return "E_OUTPUT_EXISTS"
            return None

        return PublicationAttempt(publish, data)

    first = contender("first.txt", b"first writer\n")
    second = contender("second.txt", b"second writer\n")
    assert_exclusive_publication((first, second), destination.read_bytes)
    assert_refused_without_changes(
        lambda: first.publish() or "unexpected success", "E_OUTPUT_EXISTS", [tmp_path]
    )


def test_worker_failure_records_native_status_and_preserves_unpublished_output(
    tmp_path: Path,
) -> None:
    child = subprocess.run([sys.executable, "-I", "-c", "raise SystemExit(7)"], check=False)
    expected = WorkerResult("failed", 7, (4096, 8192))
    result = WorkerResult("failed", child.returncode, (4096, 8192))
    publication = tmp_path / "delivery"
    assert_worker_closed(result, expected, live_descendants=list, publication=publication)
    with pytest.raises(ContractViolation, match="survived"):
        assert_worker_closed(
            result, expected, live_descendants=lambda: [1], publication=publication
        )
    publication.mkdir()
    with pytest.raises(ContractViolation, match="published"):
        assert_worker_closed(result, expected, live_descendants=list, publication=publication)


@pytest.mark.parametrize("reason", ["timeout", "cancelled"])
def test_worker_evidence_refuses_live_process_after_timeout_or_cancellation(
    tmp_path: Path, reason: str
) -> None:
    with subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"]) as child:
        status = WorkerResult(reason, None)

        def still_live() -> list[int]:
            return [child.pid] if child.poll() is None else []

        try:
            with pytest.raises(ContractViolation, match="survived"):
                assert_worker_closed(
                    status, status, live_descendants=still_live, publication=tmp_path / "delivery"
                )
        finally:
            child.terminate()
            child.wait(timeout=10)
        assert_worker_closed(
            status, status, live_descendants=still_live, publication=tmp_path / "delivery"
        )
