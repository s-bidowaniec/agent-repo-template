"""Structured JSON-lines logging to stderr (``log-record/1``).

Stdout is reserved for the envelope (or MCP frames). Every record carries
``ts``, ``level``, ``logger``, ``event`` and ``run_id``.

Usage:
    log = configure_logging("example-cli", run_id="r1")
    log.info("command finished", extra={"event": "command.finish", "fields": {"duration_ms": 3}})
"""

from __future__ import annotations

import json
import logging
import os
import sys
import uuid
from datetime import UTC, datetime
from typing import TextIO

ENV_PREFIX = "EXAMPLE_CLI_"
_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


class JsonLinesFormatter(logging.Formatter):
    """Format each record as one compact JSON object with sorted keys."""

    def __init__(self, *, logger_name: str, run_id: str) -> None:
        super().__init__()
        self._logger_name = logger_name
        self._run_id = run_id

    def format(self, record: logging.LogRecord) -> str:
        """Return ``record`` as one JSON line (sorted keys, no trailing newline)."""
        stamp = datetime.fromtimestamp(record.created, tz=UTC)
        payload: dict[str, object] = {
            "ts": stamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{stamp.microsecond // 1000:03d}Z",
            "level": record.levelname.lower(),
            "logger": self._logger_name,
            "event": getattr(record, "event", "log"),
            "run_id": self._run_id,
            "msg": record.getMessage(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update({k: v for k, v in fields.items() if k not in payload})
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def run_id_from_env() -> str:
    """Reuse the caller's run id (``<PREFIX>RUN_ID``) or create a new one."""
    return os.environ.get(f"{ENV_PREFIX}RUN_ID") or uuid.uuid4().hex


def configure_logging(name: str, *, run_id: str, stream: TextIO | None = None) -> logging.Logger:
    """Return a logger that writes JSON lines to ``stream`` (default stderr).

    The level comes from ``<PREFIX>LOG_LEVEL`` (debug|info|warning|error,
    default warning). Configuring twice replaces the handler; nothing else in
    the process is touched (no root logger changes).
    """
    level_name = os.environ.get(f"{ENV_PREFIX}LOG_LEVEL", "warning").lower()
    logger = logging.getLogger(name)
    logger.setLevel(_LEVELS.get(level_name, logging.WARNING))
    logger.propagate = False
    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.setFormatter(JsonLinesFormatter(logger_name=name, run_id=run_id))
    logger.handlers = [handler]
    return logger
