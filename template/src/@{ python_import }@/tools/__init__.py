"""Discover public tool modules for CLI and MCP adapters."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from pkgutil import iter_modules
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass(frozen=True)
class Tool:
    """A discovered handler and the metadata exposed by adapters."""

    name: str
    description: str
    run: Callable[[str], str]

    @property
    def command(self) -> str:
        """Return the CLI spelling of the tool name."""
        return self.name.replace("_", "-")


def discover_tools() -> tuple[Tool, ...]:
    """Load each public module in deterministic name order."""
    tools = []
    for entry in sorted(iter_modules(__path__), key=lambda item: item.name):
        if entry.ispkg or entry.name.startswith("_"):
            continue
        module = import_module(f".{entry.name}", __name__)
        if not module.__doc__ or not callable(module.run):
            raise ValueError(f"{entry.name} needs a module description and run handler")
        tools.append(Tool(entry.name, module.__doc__.strip().splitlines()[0], module.run))
    return tuple(tools)
