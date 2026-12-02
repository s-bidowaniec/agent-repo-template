"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import make_template, render


@pytest.fixture(scope="session")
def template_src(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A git copy of the template tagged v1.0.0rc1 (copier needs tags for updates)."""
    return make_template(tmp_path_factory.mktemp("tpl") / "agent-repo-template")


@pytest.fixture
def renderer(template_src: Path, tmp_path: Path) -> Callable[..., Path]:
    """Return a function rendering a profile into a fresh directory."""

    def _render(**answers: str) -> Path:
        return render(template_src, tmp_path / "out", **answers)

    return _render
