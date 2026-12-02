"""Cross-language contract test: the Python and Rust CLIs must agree.

For every case both implementations must
- exit with the same code,
- print exactly one envelope that validates against cli-envelope/1,
- produce the same canonical JSON after normalizing volatile fields
  (meta.duration_ms, human-readable error.message and error.hint),
- write only JSON-lines log records (log-record/1) to stderr.

The Rust binary is taken from $EXAMPLE_CLI_RS_BIN or target/debug/example-cli.
Set CONTRACT_REQUIRE_ALL=1 (as `just contract` does) to fail instead of skip
when it is missing. Copy this file into consumer repos to pin their CLIs.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas"
RUST_BIN = Path(os.environ.get("EXAMPLE_CLI_RS_BIN", ROOT / "target" / "debug" / "example-cli"))


def _schema(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return loaded


ENVELOPE = _schema("cli-envelope.v1.schema.json")
LOG_RECORD = _schema("log-record.v1.schema.json")


def _implementations() -> dict[str, list[str]]:
    impls = {"python": [sys.executable, "-m", "example_cli"]}
    if RUST_BIN.is_file():
        impls["rust"] = [str(RUST_BIN)]
    elif os.environ.get("CONTRACT_REQUIRE_ALL") == "1":
        pytest.fail(f"Rust binary missing at {RUST_BIN}; run `cargo build` first")
    return impls


def _invoke(cmd: list[str], argv: list[str]) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    env = {**os.environ, "EXAMPLE_CLI_LOG_LEVEL": "info", "EXAMPLE_CLI_RUN_ID": "contract"}
    proc = subprocess.run([*cmd, *argv], capture_output=True, check=False, env=env, timeout=60)
    out = proc.stdout.decode("utf-8")
    assert out.endswith("\n") and out.count("\n") == 1, f"stdout must be one line: {out!r}"
    envelope: dict[str, Any] = json.loads(out)
    jsonschema.validate(envelope, ENVELOPE)
    logs = [json.loads(line) for line in proc.stderr.decode("utf-8").splitlines() if line]
    for record in logs:
        jsonschema.validate(record, LOG_RECORD)
        assert record["run_id"] == "contract"
    return proc.returncode, envelope, logs


def _normalized(envelope: dict[str, Any]) -> str:
    doc = copy.deepcopy(envelope)
    doc["meta"]["duration_ms"] = 0
    if doc["error"] is not None:
        doc["error"]["message"] = "<message>"
        doc["error"]["hint"] = "<hint>"
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@pytest.fixture
def legacy_file(tmp_path: Path) -> Path:
    path = tmp_path / "legacy.txt"
    path.write_bytes("Größe € 5".encode("cp1252"))
    return path


CASES: list[tuple[str, list[str]]] = [
    ("hash-ascii", ["hash", "--text", "abc"]),
    ("hash-unicode", ["hash", "--text", "zażółć €"]),
    ("no-command", []),
    ("unknown-command", ["frobnicate"]),
    ("missing-arg", ["hash"]),
    ("bad-choice", ["read-text", "--path", "x", "--encoding", "latin-9"]),
    ("missing-file", ["read-text", "--path", "definitely-missing.txt"]),
    ("cp1252-as-utf8", ["read-text", "--path", "{legacy}"]),
    ("cp1252-explicit", ["read-text", "--path", "{legacy}", "--encoding", "cp1252"]),
]


@pytest.mark.parametrize(("case_id", "argv"), CASES, ids=[c[0] for c in CASES])
def test_same_envelope_shape_and_exit_code(
    case_id: str, argv: list[str], legacy_file: Path
) -> None:
    argv = [a.replace("{legacy}", str(legacy_file)) for a in argv]
    results = {name: _invoke(cmd, argv) for name, cmd in _implementations().items()}
    exits = {name: r[0] for name, r in results.items()}
    shapes = {name: _normalized(r[1]) for name, r in results.items()}
    assert len(set(exits.values())) == 1, f"{case_id}: exit codes differ {exits}"
    assert len(set(shapes.values())) == 1, f"{case_id}: envelopes differ {shapes}"
