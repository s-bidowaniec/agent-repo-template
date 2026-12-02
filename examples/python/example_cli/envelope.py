r"""Build and serialize the machine CLI envelope (``cli-envelope/1``).

Serialization is canonical so that Python and Rust tools emit identical bytes
for identical results: sorted keys, compact separators, UTF-8, no NaN, one
trailing LF.

Example:
    >>> render(success({"answer": 42}, duration_ms=0))
    '{"data":{"answer":42},"error":null,"meta":{"duration_ms":0,"truncated":false},"ok":true}\n'

"""

from __future__ import annotations

import json

from example_cli.errors import ToolError
from example_cli.jsontypes import JsonObject


def _meta(duration_ms: int, *, truncated: bool) -> JsonObject:
    return {"duration_ms": max(duration_ms, 0), "truncated": truncated}


def success(data: JsonObject, *, duration_ms: int, truncated: bool = False) -> JsonObject:
    """Return a success envelope wrapping ``data``."""
    return {
        "ok": True,
        "data": data,
        "error": None,
        "meta": _meta(duration_ms, truncated=truncated),
    }


def failure(err: ToolError, *, duration_ms: int) -> JsonObject:
    """Return an error envelope for a classified ``ToolError``."""
    error: JsonObject = {
        "code": err.code.value,
        "message": err.message,
        "retryable": err.retryable,
        "hint": err.hint,
    }
    if err.context is not None:
        error["context"] = err.context
    return {"ok": False, "data": None, "error": error, "meta": _meta(duration_ms, truncated=False)}


def render(envelope: JsonObject) -> str:
    """Serialize an envelope canonically, terminated by exactly one LF."""
    body = json.dumps(
        envelope,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return body + "\n"
