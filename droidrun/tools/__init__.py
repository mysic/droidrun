"""Droidrun tools with lazy legacy exports.

Importing a lightweight submodule such as the reverse monitor must not eagerly
load every device driver and LLM integration.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

_LAZY_EXPORTS = {
    "AndroidDriver": ("droidrun.tools.driver.android", "AndroidDriver"),
    "DeviceDriver": ("droidrun.tools.driver.base", "DeviceDriver"),
    "PortalDriver": ("droidrun.tools.driver.portal", "PortalDriver"),
    "RecordingDriver": ("droidrun.tools.driver.recording", "RecordingDriver"),
    "create_driver_from_device_config": (
        "droidrun.tools.driver.factory",
        "create_driver_from_device_config",
    ),
    "UIState": ("droidrun.tools.ui.state", "UIState"),
    "StateProvider": ("droidrun.tools.ui.provider", "StateProvider"),
    "AndroidStateProvider": ("droidrun.tools.ui.provider", "AndroidStateProvider"),
}

__all__ = [
    "DeviceDriver",
    "AndroidDriver",
    "PortalDriver",
    "RecordingDriver",
    "create_driver_from_device_config",
    "UIState",
    "StateProvider",
    "AndroidStateProvider",
]


def __getattr__(name: str) -> Any:
    export = _LAZY_EXPORTS.get(name)
    if export is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute = export
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value


if TYPE_CHECKING:
    from droidrun.tools.driver.android import AndroidDriver
    from droidrun.tools.driver.base import DeviceDriver
    from droidrun.tools.driver.factory import create_driver_from_device_config
    from droidrun.tools.driver.portal import PortalDriver
    from droidrun.tools.driver.recording import RecordingDriver
    from droidrun.tools.ui.provider import AndroidStateProvider, StateProvider
    from droidrun.tools.ui.state import UIState
