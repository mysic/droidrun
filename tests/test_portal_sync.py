from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from droidrun.control_plane.portal_sync import (
    InvalidSyncRequest,
    PortalSyncDispatcher,
    SyncSectionUnavailable,
)
from droidrun.control_plane.sync_sections import build_portal_sync_dispatcher


def _request(sections: dict[str, object]) -> dict[str, object]:
    return {
        "protocolVersion": 2,
        "requestId": "request-1",
        "deviceId": "device-1",
        "sections": sections,
    }


def _section(data: Mapping[str, Any]) -> dict[str, object]:
    return {"schemaVersion": 1, "data": dict(data)}


def test_dispatcher_routes_each_registered_section_without_knowing_its_fields() -> None:
    dispatcher = PortalSyncDispatcher()
    dispatcher.register(
        "example.alpha",
        schema_version=1,
        handler=lambda data: {"reply": data["value"] + 1},
    )
    dispatcher.register(
        "example.beta",
        schema_version=1,
        handler=lambda data: {"reply": str(data["value"]).upper()},
    )

    response = dispatcher.dispatch(
        _request(
            {
                "example.alpha": _section({"value": 2}),
                "example.beta": _section({"value": "ok"}),
            }
        )
    )

    assert response == {
        "protocolVersion": 2,
        "requestId": "request-1",
        "sections": {
            "example.alpha": {
                "schemaVersion": 1,
                "status": "ok",
                "data": {"reply": 3},
            },
            "example.beta": {
                "schemaVersion": 1,
                "status": "ok",
                "data": {"reply": "OK"},
            },
        },
    }


def test_unknown_and_unsupported_sections_are_explicit_and_do_not_block_others() -> None:
    dispatcher = PortalSyncDispatcher()
    dispatcher.register(
        "example.known",
        schema_version=1,
        handler=lambda data: {"ok": True},
    )

    response = dispatcher.dispatch(
        _request(
            {
                "example.known": {"schemaVersion": 2, "data": {}},
                "example.missing": _section({}),
            }
        )
    )

    assert response["sections"]["example.known"]["status"] == "unsupported"
    assert response["sections"]["example.missing"]["status"] == "unsupported"


def test_section_unavailability_is_isolated_from_other_successful_sections() -> None:
    dispatcher = PortalSyncDispatcher()

    def unavailable(_: Mapping[str, Any]) -> Mapping[str, Any]:
        raise SyncSectionUnavailable("catalog_unavailable")

    dispatcher.register("example.failed", schema_version=1, handler=unavailable)
    dispatcher.register("example.good", schema_version=1, handler=lambda _: {"value": 1})

    response = dispatcher.dispatch(
        _request(
            {
                "example.failed": _section({}),
                "example.good": _section({}),
            }
        )
    )

    assert response["sections"]["example.failed"] == {
        "schemaVersion": 1,
        "status": "unavailable",
        "reason": "catalog_unavailable",
    }
    assert response["sections"]["example.good"]["status"] == "ok"


@pytest.mark.parametrize(
    "document",
    [
        {},
        {"protocolVersion": 1, "requestId": "r", "deviceId": "d", "sections": {}},
        {"protocolVersion": True, "requestId": "r", "deviceId": "d", "sections": {}},
        {"protocolVersion": 2, "requestId": "", "deviceId": "d", "sections": {}},
        {"protocolVersion": 2, "requestId": "r", "deviceId": "d", "sections": []},
        {
            "protocolVersion": 2,
            "requestId": "r",
            "deviceId": "d",
            "sections": {"example": {"schemaVersion": True, "data": {}}},
        },
        {
            "protocolVersion": 2,
            "requestId": "r",
            "deviceId": "d",
            "sections": {"example": {"schemaVersion": 1, "data": []}},
        },
    ],
)
def test_dispatcher_rejects_invalid_envelopes(document: object) -> None:
    with pytest.raises(InvalidSyncRequest):
        PortalSyncDispatcher().dispatch(document)  # type: ignore[arg-type]


def test_control_plane_sections_delegate_model_and_workflow_domains() -> None:
    calls: list[object] = []

    class Service:
        def sync_model_bundles(
            self,
            width: int,
            height: int,
            models: list[dict[str, object]],
        ) -> dict[str, object]:
            calls.append(("models", width, height, models))
            return {"bundles": []}

        def sync_portal_workflows(
            self,
            installed: list[dict[str, object]],
        ) -> dict[str, object]:
            calls.append(("workflows", installed))
            return {"workflows": []}

    dispatcher = build_portal_sync_dispatcher(Service())  # type: ignore[arg-type]
    response = dispatcher.dispatch(
        _request(
            {
                "vision.models": _section(
                    {
                        "resolution": {"width": 416, "height": 896},
                        "models": [
                            {
                                "appId": "douyin",
                                "modelId": "coins",
                                "version": "1.0.0",
                                "engine": "onnxruntime",
                            }
                        ],
                    }
                ),
                "portal.workflows": _section(
                    {
                        "installed": [
                            {
                                "bundleId": "wf-1",
                                "workflowId": "daily",
                                "version": "1.0.0",
                            }
                        ]
                    }
                ),
            }
        )
    )

    assert response["sections"]["vision.models"]["status"] == "ok"
    assert response["sections"]["portal.workflows"]["status"] == "ok"
    assert calls[0][0] == "models"
    assert calls[1][0] == "workflows"


def test_shared_protocol_v2_fixture_round_trips_through_control_dispatcher() -> None:
    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / "portal-control-sync-v2.json").read_text(
            encoding="utf-8"
        )
    )

    class Service:
        def sync_model_bundles(self, width: int, height: int, models: object):
            return {"bundles": []}

        def sync_portal_workflows(self, installed: object):
            return {"workflows": []}

    response = build_portal_sync_dispatcher(Service()).dispatch(fixture["request"])

    assert response == fixture["response"]
