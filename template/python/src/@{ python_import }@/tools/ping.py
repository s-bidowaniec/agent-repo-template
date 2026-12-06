"""Return a readiness message."""

from __future__ import annotations


def run(value: str) -> str:
    """Return the provided message, using a default when empty."""
    return value or "ready"
