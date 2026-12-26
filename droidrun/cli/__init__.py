"""Command-line packages for the control plane and retained legacy CLI."""

from __future__ import annotations

from importlib import import_module
from typing import Any


__all__ = ["cli"]


def __getattr__(name: str) -> Any:
    # Preserve ``from droidrun.cli import cli`` without loading the legacy
    # Agent stack when callers only import a submodule such as ``cli.tui``.
    if name == "cli":
        value = import_module("droidrun.cli.main").cli
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
