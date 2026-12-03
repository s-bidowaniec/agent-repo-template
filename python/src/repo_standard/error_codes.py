"""Merge a repository's error-code extensions with the managed catalog."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from repo_standard.docs import standard_data
from repo_standard.findings import Finding

MANAGED = "schemas/error-codes.v1.json"
LOCAL = "schemas/error-codes.local.json"
CODE = re.compile(r"E_[A-Z][A-Z0-9_]*")
ERROR_EXITS = {2, 3, 4, 5}


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("the local error catalog contains a duplicate JSON key")
    return obj


def _valid_entry(entry: object) -> bool:
    return (
        isinstance(entry, dict)
        and entry.keys() == {"exit", "retryable", "meaning"}
        and type(entry["exit"]) is int
        and entry["exit"] in ERROR_EXITS
        and isinstance(entry["retryable"], bool)
        and isinstance(entry["meaning"], str)
        and bool(entry["meaning"].strip())
    )


def load_error_catalog(root: Path) -> dict[str, Any]:
    """Return the bundled catalog with validated repository-owned codes added."""
    catalog: dict[str, Any] = json.loads(
        (standard_data() / "template" / MANAGED).read_text(encoding="utf-8")
    )
    try:
        text = (root / LOCAL).read_text(encoding="utf-8")
    except FileNotFoundError:
        return catalog
    except (OSError, UnicodeError) as exc:
        raise ValueError("the local error catalog must be a readable UTF-8 file") from exc
    try:
        local = json.loads(text, object_pairs_hook=_unique_keys)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in the local error catalog at line {exc.lineno}") from exc
    if (
        not isinstance(local, dict)
        or local.keys() != {"schema_version", "codes"}
        or local["schema_version"] != catalog["schema_version"]
        or not isinstance(local["codes"], dict)
    ):
        raise ValueError("expected schema_version error-codes/1 and a codes object")
    codes = catalog["codes"]
    for code, entry in local["codes"].items():
        if not CODE.fullmatch(code):
            raise ValueError("local error codes must match E_[A-Z][A-Z0-9_]*")
        if code in codes:
            raise ValueError(f"local error code {code} collides with the managed catalog")
        if not _valid_entry(entry):
            raise ValueError(
                f"local error code {code} needs exit 2, 3, 4 or 5, a boolean retryable and a meaning"
            )
    codes.update(local["codes"])
    return catalog


def check_error_catalog(root: Path) -> list[Finding]:
    """Report invalid local error catalog extensions during conformance."""
    try:
        load_error_catalog(root)
    except ValueError as exc:
        return [Finding("STD-010.error-catalog", LOCAL, str(exc))]
    return []
