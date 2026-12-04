"""Content signatures for STD-030, independent of file names and suffixes."""

from __future__ import annotations

import re
from collections import Counter

SAMPLE_BYTES = 64 * 1024
MIN_COORDINATE_ROWS = 8
_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
_NUMERIC_TOKEN = re.compile(_NUMBER)
_MESH_RECORD = re.compile(
    rf"MESH2D|(?:ND[ \t]+[0-9]+(?:[ \t]+{_NUMBER}){{3}}"
    r"|E3T(?:[ \t]+[0-9]+){5}|E4Q(?:[ \t]+[0-9]+){6})(?:[ \t]+.*)?",
    re.IGNORECASE | re.ASCII,
)


def text_content(data: bytes) -> str | None:
    """Decode text with the encodings used by Git sources and SMS mesh exports."""
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _coordinate_shape(line: str) -> tuple[str, int] | None:
    separator = "," if "," in line else ";" if ";" in line else None
    values = line.split(separator)
    if len(values) in (2, 3) and all(_NUMERIC_TOKEN.fullmatch(value.strip()) for value in values):
        return separator or "whitespace", len(values)
    return None


def data_signature(text: str) -> str | None:
    """Classify a complete-line sample as a mesh or a dense coordinate series."""
    rows: Counter[tuple[str, int]] = Counter()
    line_count = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _MESH_RECORD.fullmatch(line):
            return "2DM mesh records"
        line_count += 1
        if (shape := _coordinate_shape(line)) is not None:
            rows[shape] += 1
    most_common = max(rows.values(), default=0)
    if most_common >= MIN_COORDINATE_ROWS and 5 * most_common >= 4 * line_count:
        return "a dense coordinate series"
    return None


def sample_text(data: bytes, size: int) -> str | None:
    """Decode up to 64 KiB and discard an incomplete final line."""
    sample = data[:SAMPLE_BYTES]
    if b"\0" in sample:
        return None
    if len(sample) < size:
        end = max(sample.rfind(b"\n"), sample.rfind(b"\r"))
        sample = sample[: end + 1]
    return text_content(sample)
