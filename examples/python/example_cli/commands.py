"""Pure command implementations. No printing, no argument parsing.

Example:
    >>> hash_text("abc")["digest"][:8]
    'ba7816bf'

"""

from __future__ import annotations

import hashlib
from pathlib import Path

from example_cli.errors import ErrorCode, ToolError
from example_cli.jsontypes import JsonObject

SUPPORTED_ENCODINGS = ("utf-8", "cp1252")


def hash_text(text: str) -> JsonObject:
    """Return the SHA-256 digest of ``text`` encoded as UTF-8."""
    raw = text.encode("utf-8")
    return {
        "algorithm": "sha256",
        "digest": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }


def decode_strict(raw: bytes, encoding: str) -> str:
    """Decode ``raw`` with an explicit encoding and refuse undefined bytes.

    Raises:
        ToolError: ``E_SCHEMA`` with the byte offset of the first bad byte.

    """
    try:
        return raw.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise ToolError(
            ErrorCode.E_SCHEMA,
            f"input is not valid {encoding}",
            hint="pass the encoding the producer used, e.g. --encoding cp1252",
            context={"encoding": encoding, "offset": exc.start},
        ) from exc


def read_text(path: Path, encoding: str) -> JsonObject:
    """Read a text file with an explicit encoding and summarize it.

    Raises:
        ToolError: ``E_NO_DATA`` if missing, ``E_PARAM`` if not a regular file,
        ``E_SCHEMA`` if undecodable.

    """
    if not path.exists():
        raise ToolError(
            ErrorCode.E_NO_DATA, "input file does not exist", context={"path": str(path)}
        )
    if not path.is_file():
        raise ToolError(
            ErrorCode.E_PARAM, "input is not a regular file", context={"path": str(path)}
        )
    raw = path.read_bytes()
    text = decode_strict(raw, encoding)
    return {
        "path": str(path),
        "encoding": encoding,
        "bytes": len(raw),
        "chars": len(text),
        "sha256_utf8": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }
