"""Shared fixtures for the Python unit tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = REPO_ROOT / "schemas"


def _load(name: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return loaded


@pytest.fixture(scope="session")
def envelope_schema() -> dict[str, Any]:
    return _load("cli-envelope.v1.schema.json")


@pytest.fixture(scope="session")
def error_catalog() -> dict[str, Any]:
    return _load("error-codes.v1.json")
