"""The Python error enum must match the shared catalog exactly."""

from __future__ import annotations

from typing import Any

import pytest

from example_cli.errors import ErrorCode, ToolError, exit_code_for


def test_enum_matches_catalog(error_catalog: dict[str, Any]) -> None:
    assert {c.value for c in ErrorCode} == set(error_catalog["codes"])


@pytest.mark.parametrize("code", list(ErrorCode))
def test_exit_and_retryable_match_catalog(code: ErrorCode, error_catalog: dict[str, Any]) -> None:
    entry = error_catalog["codes"][code.value]
    assert exit_code_for(code) == entry["exit"]
    assert ToolError(code, "x").retryable is entry["retryable"]


def test_empty_message_is_rejected() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        ToolError(ErrorCode.E_PARAM, "")
