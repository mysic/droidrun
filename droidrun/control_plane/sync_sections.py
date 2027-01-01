"""Compile-time registration of control-plane synchronization sections."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from droidrun.control_plane.portal_sync import (
    InvalidSyncRequest,
    PortalSyncDispatcher,
    SyncSectionUnavailable,
)
from droidrun.control_plane.service import SyncUnavailableError

MODELS_SECTION = "vision.models"
WORKFLOWS_SECTION = "portal.workflows"
SCHEMA_VERSION = 1


def build_portal_sync_dispatcher(
    service: Any,
    *,
    before_models: Callable[[], None] | None = None,
) -> PortalSyncDispatcher:
    """Register the current, trusted domains without teaching the dispatcher their fields."""
    dispatcher = PortalSyncDispatcher()

    def models(data: Mapping[str, Any]) -> dict[str, object]:
        try:
            resolution, installed = _model_request(data)
            if before_models is not None:
                before_models()
            return service.sync_model_bundles(
                resolution["width"],
                resolution["height"],
                installed,
            )
        except SyncUnavailableError as error:
            raise SyncSectionUnavailable("model_catalog_unavailable") from error
        except ValueError as error:
            raise InvalidSyncRequest(str(error)) from error

    def workflows(data: Mapping[str, Any]) -> dict[str, object]:
        try:
            installed = _installed_workflows(data)
            return service.sync_portal_workflows(installed)
        except SyncUnavailableError as error:
            raise SyncSectionUnavailable("workflow_catalog_unavailable") from error
        except ValueError as error:
            raise InvalidSyncRequest(str(error)) from error

    dispatcher.register(
        MODELS_SECTION,
        schema_version=SCHEMA_VERSION,
        handler=models,
    )
    dispatcher.register(
        WORKFLOWS_SECTION,
        schema_version=SCHEMA_VERSION,
        handler=workflows,
    )
    return dispatcher


def _model_request(
    data: Mapping[str, Any],
) -> tuple[dict[str, int], list[dict[str, object]]]:
    raw_resolution = data.get("resolution")
    raw_models = data.get("models")
    if not isinstance(raw_resolution, Mapping):
        raise ValueError("model sync resolution must be an object")
    if not isinstance(raw_models, list):
        raise ValueError("model sync models must be an array")
    width = raw_resolution.get("width")
    height = raw_resolution.get("height")
    if (
        isinstance(width, bool)
        or isinstance(height, bool)
        or not isinstance(width, int)
        or not isinstance(height, int)
        or width <= 0
        or height <= 0
    ):
        raise ValueError("model sync resolution is invalid")
    models: list[dict[str, object]] = []
    for item in raw_models:
        if not isinstance(item, Mapping):
            raise ValueError("installed model entry must be an object")
        app_id = item.get("appId")
        if app_id is not None and (not isinstance(app_id, str) or not app_id.strip()):
            raise ValueError("installed model appId is invalid")
        for field in ("modelId", "version"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"installed model {field} is invalid")
        engine = item.get("engine")
        if engine is not None and (not isinstance(engine, str) or not engine.strip()):
            raise ValueError("installed model engine is invalid")
        models.append(dict(item))
    return {"width": width, "height": height}, models


def _installed_workflows(data: Mapping[str, Any]) -> list[dict[str, object]]:
    raw_installed = data.get("installed")
    if not isinstance(raw_installed, list):
        raise ValueError("workflow sync installed must be an array")
    installed: list[dict[str, object]] = []
    for item in raw_installed:
        if not isinstance(item, Mapping):
            raise ValueError("installed workflow entry must be an object")
        for field in ("bundleId", "workflowId", "version"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"installed workflow {field} is invalid")
        installed.append(dict(item))
    return installed
