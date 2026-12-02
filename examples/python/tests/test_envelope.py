"""Canonical serialization of the envelope."""

from __future__ import annotations

from example_cli.envelope import failure, render, success
from example_cli.errors import ErrorCode, ToolError


def test_success_bytes_are_canonical() -> None:
    assert render(success({"b": 1, "a": "ü"}, duration_ms=7)) == (
        '{"data":{"a":"ü","b":1},"error":null,"meta":{"duration_ms":7,"truncated":false},"ok":true}\n'
    )


def test_failure_omits_absent_context() -> None:
    env = failure(ToolError(ErrorCode.E_NO_DATA, "missing"), duration_ms=0)
    assert env["error"] == {
        "code": "E_NO_DATA",
        "hint": "",
        "message": "missing",
        "retryable": False,
    }
