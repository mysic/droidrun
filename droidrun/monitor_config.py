"""Configuration for the local browser activity monitor."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import yaml

from droidrun.config_paths import default_config_path

DEFAULT_MONITOR_HOST = "127.0.0.1"
DEFAULT_MONITOR_PORT = 8766


def default_user_config_path() -> Path:
    """Return the control-plane configuration path at the project root."""
    return default_config_path()


@dataclass(frozen=True)
class ActivityMonitorConfig:
    host: str = DEFAULT_MONITOR_HOST
    port: int | None = None
    open_browser: bool = False

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ActivityMonitorConfig":
        raw_port = value.get("port")
        if isinstance(raw_port, bool) or not isinstance(raw_port, int):
            raise ValueError("monitor.port must be an integer from 0 to 65535")
        if not 0 <= raw_port <= 65_535:
            raise ValueError("monitor.port must be an integer from 0 to 65535")

        host = value.get("host", DEFAULT_MONITOR_HOST)
        if not isinstance(host, str) or not host.strip():
            raise ValueError("monitor.host must be a non-empty string")

        open_browser = value.get("open", False)
        if not isinstance(open_browser, bool):
            raise ValueError("monitor.open must be true or false")

        return cls(
            host=host.strip(),
            port=raw_port,
            open_browser=open_browser,
        )


def load_activity_monitor_config(
    config_path: str | Path | None = None,
) -> ActivityMonitorConfig | None:
    """Load the optional monitor section from Droidrun's YAML config file.

    ``config_path`` is for callers that already know which file to use. The
    default is the control-plane root ``config.yaml``; environment variables
    are intentionally not consulted.
    """
    path = (
        Path(config_path).expanduser()
        if config_path is not None
        else default_user_config_path()
    )
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as source:
            document = yaml.safe_load(source)
    except (OSError, yaml.YAMLError) as error:
        raise ValueError(f"cannot read monitor config {path}: {error}") from error
    if document is None:
        return None
    if not isinstance(document, Mapping):
        raise ValueError(f"config file must contain a mapping: {path}")
    monitor = document.get("monitor")
    if monitor is None:
        return None
    if not isinstance(monitor, Mapping):
        raise ValueError("monitor must be a mapping with port and open fields")
    enabled = monitor.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("monitor.enabled must be true or false")
    if not enabled:
        return None
    if monitor.get("port") is None:
        return None
    return ActivityMonitorConfig.from_mapping(monitor)
