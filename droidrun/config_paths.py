"""Canonical locations for files shipped with the control-plane checkout."""

from __future__ import annotations

from pathlib import Path


def control_root() -> Path:
    """Return the control-side project root containing this package."""
    return Path(__file__).resolve().parent.parent


def default_config_path() -> Path:
    """Return the control-plane configuration file at the project root."""
    return control_root() / "config.yaml"
