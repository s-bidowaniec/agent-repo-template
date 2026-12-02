"""Behaviour of the Python CLI at its public boundary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from example_cli.cli import main, run


def _envelope(out: str, schema: dict[str, Any]) -> dict[str, Any]:
    assert out.endswith("\n") and out.count("\n") == 1, "exactly one line on stdout"
    doc: dict[str, Any] = json.loads(out)
    jsonschema.validate(doc, schema)
    return doc


def test_hash_success(envelope_schema: dict[str, Any]) -> None:
    out, code = run(["hash", "--text", "abc"])
    doc = _envelope(out, envelope_schema)
    assert code == 0
    assert doc["data"]["digest"].startswith("ba7816bf")


@pytest.mark.parametrize(
    ("argv", "expected_code", "expected_exit"),
    [
        ([], "E_PARAM", 2),
        (["nope"], "E_PARAM", 2),
        (["hash"], "E_PARAM", 2),
        (["read-text", "--path", "does-not-exist.txt"], "E_NO_DATA", 3),
    ],
)
def test_refusals(
    argv: list[str], expected_code: str, expected_exit: int, envelope_schema: dict[str, Any]
) -> None:
    out, code = run(argv)
    doc = _envelope(out, envelope_schema)
    assert (doc["error"]["code"], code) == (expected_code, expected_exit)


def test_cp1252_needs_explicit_encoding(tmp_path: Path, envelope_schema: dict[str, Any]) -> None:
    sample = tmp_path / "legacy.txt"
    sample.write_bytes("Straße".encode("cp1252"))
    out, code = run(["read-text", "--path", str(sample)])
    assert code == 2
    assert _envelope(out, envelope_schema)["error"]["context"] == {"encoding": "utf-8", "offset": 4}
    out, code = run(["read-text", "--path", str(sample), "--encoding", "cp1252"])
    assert code == 0
    assert _envelope(out, envelope_schema)["data"]["chars"] == 6


def test_help_is_text_and_exit_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0
    assert capsys.readouterr().out.startswith("usage:")


def test_logs_are_json_lines_on_stderr(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXAMPLE_CLI_LOG_LEVEL", "info")
    monkeypatch.setenv("EXAMPLE_CLI_RUN_ID", "run-1")
    assert main(["hash", "--text", "x"]) == 0
    records = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert records and all(r["run_id"] == "run-1" for r in records)
    assert {"ts", "level", "logger", "event"} <= set(records[-1])
