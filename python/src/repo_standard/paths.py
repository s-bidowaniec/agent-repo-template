"""Resolve portable repository-relative paths for declared checks."""

from __future__ import annotations

import re
import stat
from pathlib import Path

from repo_standard.config import ConfigError

PATH_PART = re.compile(r"\.?[A-Za-z0-9_][A-Za-z0-9_.-]*", re.ASCII)
WINDOWS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", re.I)
WINDOWS_REPARSE_POINT = 0x400


def portable_parts(value: object) -> tuple[str, ...]:
    """Validate path syntax before any filesystem lookup."""
    parts = tuple(value.split("/")) if isinstance(value, str) else ()
    if not parts or any(
        not PATH_PART.fullmatch(part) or part.endswith(".") or WINDOWS_DEVICE.fullmatch(part)
        for part in parts
    ):
        raise ConfigError("expected a portable repository-relative path")
    return parts


def is_link(path: Path) -> bool:
    """Recognize symbolic links and Windows reparse points without following them."""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & WINDOWS_REPARSE_POINT
    )


def confined_path(root: Path, value: str, *, allow_missing: bool = False) -> Path:
    """Resolve a declared path under a trusted root without traversing links."""
    path = root
    for part in portable_parts(value):
        path /= part
        try:
            linked = is_link(path)
        except FileNotFoundError:
            if allow_missing:
                continue
            raise ConfigError(f"missing path in declared path: {value}") from None
        if linked:
            raise ConfigError(f"link in declared path: {value}")
    return path
