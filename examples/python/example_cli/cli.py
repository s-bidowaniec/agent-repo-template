"""Process boundary: parse arguments, run one command, print one envelope.

Contract (docs/PLATFORM_CONTRACT.md, section "CLI envelope"):
- ``--help`` / ``--version`` print text and exit 0;
- every other invocation prints exactly one envelope on stdout;
- logs go to stderr as JSON lines;
- the exit code comes from the error code table.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from example_cli import __version__
from example_cli.commands import SUPPORTED_ENCODINGS, hash_text, read_text
from example_cli.envelope import failure, render, success
from example_cli.errors import ErrorCode, ToolError, exit_code_for
from example_cli.jsontypes import JsonObject
from example_cli.logs import configure_logging, run_id_from_env

TOOL_NAME = "example-cli"


class _Parser(argparse.ArgumentParser):
    """ArgumentParser that raises ``E_PARAM`` instead of printing usage and exiting."""

    def error(self, message: str) -> NoReturn:
        raise ToolError(ErrorCode.E_PARAM, message, hint="run with --help")


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser (exposed for tests and docs generation)."""
    parser = _Parser(prog=TOOL_NAME, description="Example tool following the platform contract.")
    parser.add_argument("--version", action="version", version=f"{TOOL_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", parser_class=_Parser)
    p_hash = sub.add_parser("hash", help="SHA-256 of a UTF-8 string")
    p_hash.add_argument("--text", required=True)
    p_read = sub.add_parser("read-text", help="decode a file with an explicit encoding")
    p_read.add_argument("--path", required=True, type=Path)
    p_read.add_argument("--encoding", default="utf-8", choices=SUPPORTED_ENCODINGS)
    return parser


def _dispatch(args: argparse.Namespace) -> JsonObject:
    if args.command == "hash":
        return hash_text(args.text)
    if args.command == "read-text":
        return read_text(args.path, args.encoding)
    raise ToolError(ErrorCode.E_PARAM, "a command is required", hint="run with --help")


def run(argv: Sequence[str]) -> tuple[str, int]:
    """Run one invocation and return ``(stdout_text, exit_code)``. No I/O on stdout."""
    log = configure_logging(TOOL_NAME, run_id=run_id_from_env())
    started = time.monotonic()
    try:
        args = build_parser().parse_args(list(argv))
        data = _dispatch(args)
    except ToolError as err:
        elapsed = int((time.monotonic() - started) * 1000)
        log.warning(
            err.message, extra={"event": "command.error", "fields": {"error_code": err.code.value}}
        )
        return render(failure(err, duration_ms=elapsed)), exit_code_for(err.code)
    except Exception as exc:  # boundary: classify the unexpected, keep the traceback on stderr
        log.exception("unexpected failure", extra={"event": "command.crash"})
        crash = ToolError(ErrorCode.E_EXECUTION, f"unexpected {type(exc).__name__}")
        elapsed = int((time.monotonic() - started) * 1000)
        return render(failure(crash, duration_ms=elapsed)), exit_code_for(crash.code)
    elapsed = int((time.monotonic() - started) * 1000)
    log.info(
        "command finished", extra={"event": "command.finish", "fields": {"duration_ms": elapsed}}
    )
    return render(success(data, duration_ms=elapsed)), 0


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point."""
    try:
        out, code = run(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:  # --help / --version: argparse already printed text
        return exc.code if isinstance(exc.code, int) else 0
    sys.stdout.write(out)
    sys.stdout.flush()
    return code
