"""Error codes, exit codes and the domain exception of the example CLI.

The mapping mirrors ``schemas/error-codes.v1.json``; a test keeps them equal.

Example:
    >>> exit_code_for(ErrorCode.E_NO_DATA)
    3
    >>> ToolError(ErrorCode.E_PARAM, "missing --text").retryable
    False

"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from example_cli.jsontypes import JsonValue


class ErrorCode(StrEnum):
    """Stable machine-readable error codes shared across all platform tools."""

    E_PARAM = "E_PARAM"
    E_SCHEMA = "E_SCHEMA"
    E_CONFIG = "E_CONFIG"
    E_OUTPUT_EXISTS = "E_OUTPUT_EXISTS"
    E_PATH_TRAVERSAL = "E_PATH_TRAVERSAL"
    E_NO_DATA = "E_NO_DATA"
    E_STALE = "E_STALE"
    E_CONFLICT = "E_CONFLICT"
    E_QA_FAIL = "E_QA_FAIL"
    E_POLICY = "E_POLICY"
    E_EXECUTION = "E_EXECUTION"
    E_RESOURCE_LIMIT = "E_RESOURCE_LIMIT"
    E_TIMEOUT = "E_TIMEOUT"
    E_DEPENDENCY = "E_DEPENDENCY"


_EXIT_CODES: Mapping[ErrorCode, int] = {
    ErrorCode.E_PARAM: 2,
    ErrorCode.E_SCHEMA: 2,
    ErrorCode.E_CONFIG: 2,
    ErrorCode.E_OUTPUT_EXISTS: 2,
    ErrorCode.E_PATH_TRAVERSAL: 2,
    ErrorCode.E_NO_DATA: 3,
    ErrorCode.E_STALE: 3,
    ErrorCode.E_CONFLICT: 3,
    ErrorCode.E_QA_FAIL: 4,
    ErrorCode.E_POLICY: 4,
    ErrorCode.E_EXECUTION: 5,
    ErrorCode.E_RESOURCE_LIMIT: 5,
    ErrorCode.E_TIMEOUT: 5,
    ErrorCode.E_DEPENDENCY: 5,
}

_RETRYABLE_BY_DEFAULT = frozenset({ErrorCode.E_TIMEOUT, ErrorCode.E_DEPENDENCY})


def exit_code_for(code: ErrorCode) -> int:
    """Return the process exit code that the contract assigns to ``code``."""
    return _EXIT_CODES[code]


class ToolError(Exception):
    """A classified failure that the process boundary turns into an envelope.

    Raise it from any layer; never catch it except at the boundary or to add
    context and re-raise.
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        hint: str = "",
        retryable: bool | None = None,
        context: Mapping[str, JsonValue] | None = None,
    ) -> None:
        if not message:
            raise ValueError("ToolError.message must not be empty")
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.retryable = code in _RETRYABLE_BY_DEFAULT if retryable is None else retryable
        self.context: dict[str, JsonValue] | None = dict(context) if context else None
