"""Protocol-neutral dispatch for Portal device synchronization."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

PROTOCOL_VERSION = 2
MAX_REQUEST_ID_LENGTH = 128


class InvalidSyncRequest(ValueError):
    """The versioned synchronization envelope or a requested section is invalid."""


class SyncSectionUnavailable(RuntimeError):
    """One domain cannot currently answer without failing other sections."""

    def __init__(self, reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("sync section reason must be non-blank")
        super().__init__(reason)
        self.reason = reason.strip()


@dataclass(frozen=True)
class _SectionProvider:
    schema_version: int
    handler: Callable[[Mapping[str, Any]], Mapping[str, Any]]


class PortalSyncDispatcher:
    """Route named sync sections while deliberately ignoring their domain fields."""

    def __init__(self) -> None:
        self._providers: dict[str, _SectionProvider] = {}

    def register(
        self,
        name: str,
        *,
        schema_version: int,
        handler: Callable[[Mapping[str, Any]], Mapping[str, Any]],
    ) -> None:
        if not isinstance(name, str) or not name or len(name) > 128:
            raise ValueError("sync section name is invalid")
        if isinstance(schema_version, bool) or schema_version <= 0:
            raise ValueError("sync section schema_version must be positive")
        if name in self._providers:
            raise ValueError(f"sync section {name!r} is already registered")
        self._providers[name] = _SectionProvider(schema_version, handler)

    def dispatch(self, document: Mapping[str, Any]) -> dict[str, object]:
        request_id, sections = _validate_envelope(document)
        responses: dict[str, object] = {}
        for name, requested in sections.items():
            schema_version, data = _validate_requested_section(name, requested)
            provider = self._providers.get(name)
            if provider is None or provider.schema_version != schema_version:
                responses[name] = {
                    "schemaVersion": schema_version,
                    "status": "unsupported",
                    "reason": "unsupported",
                }
                continue
            try:
                result = provider.handler(data)
            except SyncSectionUnavailable as error:
                responses[name] = {
                    "schemaVersion": schema_version,
                    "status": "unavailable",
                    "reason": error.reason,
                }
                continue
            if not isinstance(result, Mapping):
                raise TypeError(f"sync section {name!r} returned non-object data")
            responses[name] = {
                "schemaVersion": schema_version,
                "status": "ok",
                "data": dict(result),
            }
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "requestId": request_id,
            "sections": responses,
        }


def _validate_envelope(
    document: Mapping[str, Any],
) -> tuple[str, Mapping[str, object]]:
    if not isinstance(document, Mapping):
        raise InvalidSyncRequest("sync request must be an object")
    version = document.get("protocolVersion")
    if isinstance(version, bool) or version != PROTOCOL_VERSION:
        raise InvalidSyncRequest("unsupported sync protocol version")
    request_id = document.get("requestId")
    if (
        not isinstance(request_id, str)
        or not request_id.strip()
        or len(request_id) > MAX_REQUEST_ID_LENGTH
    ):
        raise InvalidSyncRequest("sync requestId is invalid")
    device_id = document.get("deviceId")
    if not isinstance(device_id, str) or not device_id.strip():
        raise InvalidSyncRequest("sync deviceId is invalid")
    sections = document.get("sections")
    if not isinstance(sections, Mapping) or not sections:
        raise InvalidSyncRequest("sync sections must be a non-empty object")
    if any(not isinstance(name, str) or not name for name in sections):
        raise InvalidSyncRequest("sync section name is invalid")
    return request_id.strip(), sections  # type: ignore[return-value]


def _validate_requested_section(
    name: str,
    value: object,
) -> tuple[int, Mapping[str, Any]]:
    if not isinstance(value, Mapping):
        raise InvalidSyncRequest(f"sync section {name!r} must be an object")
    schema_version = value.get("schemaVersion")
    if (
        isinstance(schema_version, bool)
        or not isinstance(schema_version, int)
        or schema_version <= 0
    ):
        raise InvalidSyncRequest(f"sync section {name!r} has invalid schemaVersion")
    data = value.get("data")
    if not isinstance(data, Mapping):
        raise InvalidSyncRequest(f"sync section {name!r} data must be an object")
    return schema_version, data
