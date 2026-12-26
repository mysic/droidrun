"""Persistent per-device display resolutions for the reverse Portal host."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Protocol

from droidrun.tools.android.vision_model_distribution import DeviceResolution

logger = logging.getLogger("droidrun")

STATE_SCHEMA_VERSION = 1
STATE_FILE_NAME = "device_resolutions.json"
_PATH_LOCKS: dict[Path, threading.RLock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


class DeviceResolutionStore(Protocol):
    def load(self, device_id: str) -> DeviceResolution | None:
        """Return the persisted resolution for a device, if present."""

    def save(self, device_id: str, resolution: DeviceResolution) -> bool:
        """Persist a resolution and return whether the stored value changed."""


class InMemoryDeviceResolutionStore:
    def __init__(self) -> None:
        self._resolutions: dict[str, DeviceResolution] = {}

    def load(self, device_id: str) -> DeviceResolution | None:
        return self._resolutions.get(device_id)

    def save(self, device_id: str, resolution: DeviceResolution) -> bool:
        if self._resolutions.get(device_id) == resolution:
            return False
        self._resolutions[device_id] = resolution
        return True


def default_device_resolution_state_path() -> Path:
    from platformdirs import user_config_dir

    return Path(user_config_dir("droidrun")) / STATE_FILE_NAME


class JsonDeviceResolutionStore:
    """Small atomic JSON store keyed by Portal's stable X-Device-ID."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = (
            Path(path).expanduser().resolve()
            if path is not None
            else default_device_resolution_state_path().resolve()
        )
        self._lock = _lock_for(self.path)

    def load(self, device_id: str) -> DeviceResolution | None:
        _validate_device_id(device_id)
        with self._lock:
            return self._read_locked().get(device_id)

    def save(self, device_id: str, resolution: DeviceResolution) -> bool:
        _validate_device_id(device_id)
        with self._lock:
            resolutions = self._read_locked()
            if resolutions.get(device_id) == resolution:
                return False
            resolutions[device_id] = resolution
            self._write_locked(resolutions)
            return True

    def _read_locked(self) -> dict[str, DeviceResolution]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            logger.warning("Ignoring unreadable device resolution state: %s", error)
            return {}
        if not isinstance(raw, dict) or raw.get("schemaVersion") != STATE_SCHEMA_VERSION:
            logger.warning("Ignoring unsupported device resolution state schema")
            return {}
        devices = raw.get("devices")
        if not isinstance(devices, dict):
            return {}

        resolutions: dict[str, DeviceResolution] = {}
        for device_id, value in devices.items():
            if not isinstance(device_id, str) or not device_id or not isinstance(value, dict):
                continue
            try:
                resolutions[device_id] = DeviceResolution(
                    width=value.get("width"),
                    height=value.get("height"),
                )
            except ValueError:
                continue
        return resolutions

    def _write_locked(self, resolutions: dict[str, DeviceResolution]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schemaVersion": STATE_SCHEMA_VERSION,
            "devices": {
                device_id: {
                    "width": resolution.width,
                    "height": resolution.height,
                }
                for device_id, resolution in sorted(resolutions.items())
            },
        }
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.",
            suffix=".tmp",
            dir=self.path.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(payload, output, ensure_ascii=False, indent=2, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, self.path)
        finally:
            temporary_path.unlink(missing_ok=True)


def _validate_device_id(device_id: str) -> None:
    if not isinstance(device_id, str) or not device_id.strip():
        raise ValueError("device_id must be a non-empty string")


def _lock_for(path: Path) -> threading.RLock:
    with _PATH_LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(path, threading.RLock())
