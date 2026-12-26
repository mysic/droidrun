"""Device driver abstractions with lazy legacy exports."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

_LAZY_EXPORTS = {
    "AndroidDriver": ("droidrun.tools.driver.android", "AndroidDriver"),
    "DeviceDisconnectedError": (
        "droidrun.tools.driver.base",
        "DeviceDisconnectedError",
    ),
    "DeviceDriver": ("droidrun.tools.driver.base", "DeviceDriver"),
    "IOSDriver": ("droidrun.tools.driver.ios", "IOSDriver"),
    "PortalDriver": ("droidrun.tools.driver.portal", "PortalDriver"),
    "RecordingDriver": ("droidrun.tools.driver.recording", "RecordingDriver"),
    "StealthDriver": ("droidrun.tools.driver.stealth", "StealthDriver"),
    "create_driver_from_device_config": (
        "droidrun.tools.driver.factory",
        "create_driver_from_device_config",
    ),
}

__all__ = [
    "DeviceDisconnectedError",
    "DeviceDriver",
    "AndroidDriver",
    "IOSDriver",
    "PortalDriver",
    "RecordingDriver",
    "StealthDriver",
    "create_driver_from_device_config",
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
    from droidrun.tools.driver.base import DeviceDisconnectedError, DeviceDriver
    from droidrun.tools.driver.factory import create_driver_from_device_config
    from droidrun.tools.driver.ios import IOSDriver
    from droidrun.tools.driver.portal import PortalDriver
    from droidrun.tools.driver.recording import RecordingDriver
    from droidrun.tools.driver.stealth import StealthDriver
