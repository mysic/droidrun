from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from droidrun.control_plane.publisher import StaticHttpsPackagePublisher
from droidrun.control_plane.service import ControlPlaneService
from droidrun.control_plane.signing import SigningKey
from droidrun.control_plane.store import ConflictError, ControlPlaneStore
from droidrun.control_plane.workflow_packages import (
    PortalWorkflowPackageError,
    portal_workflow_payload,
    sign_portal_workflow_package,
    verify_portal_workflow_package,
)


FIXTURE = Path(__file__).parent / "fixtures" / "portal_workflow_package.json"


def signing_key() -> SigningKey:
    return SigningKey(Ed25519PrivateKey.from_private_bytes(bytes(range(32))))


def fixture_document() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def unsigned_v2_fixture() -> dict:
    document = fixture_document()
    unsigned = {
        key: value
        for key, value in document.items()
        if key not in {"payload_sha256", "key_id", "signature"}
    }
    unsigned["schema_version"] = 2
    workflow = unsigned["workflow"]
    workflow["entry_state"] = "video_feed"
    workflow["states"] = [deepcopy(workflow["states"][0]), deepcopy(workflow["states"][0])]
    workflow["states"][0]["id"] = "video_feed"
    workflow["states"][1]["id"] = "video_feed_after"
    workflow["steps"] = [
        {
            "id": "watch-next-video",
            "from_state": "video_feed",
            "action": "SWIPE_UP",
            "success_state": "video_feed_after",
            "next_step_id": "watch-next-video",
            "max_attempts": 1,
            "retry_while_source_state_confirmed": False,
            "timeout_ms": 30000,
            "effect_wait_ms": 1500,
            "wait_before": {
                "kind": "uniform_random_ms",
                "minimum_ms": 6000,
                "maximum_ms": 12000,
            },
        }
    ]
    workflow["max_steps"] = 100
    workflow["max_actions"] = 100
    workflow["timeout_ms"] = 3600000
    return unsigned


def test_shared_fixture_verifies_and_tampering_fails() -> None:
    document = fixture_document()
    key = signing_key()
    assert key.key_id == "56475aa75463474c"
    assert verify_portal_workflow_package(document, key)
    assert document["payload_sha256"] == "f572870b423787647f474e267101a9ca4ac7db341261ed410ae049f56b6c87c5"

    tampered = json.loads(json.dumps(document))
    tampered["workflow"]["name"] = "tampered"
    assert not verify_portal_workflow_package(tampered, key)
    assert portal_workflow_payload(tampered)["workflow"]["name"] == "tampered"


def test_region_action_yolo_locator_is_signed_and_requires_unique_button() -> None:
    document = fixture_document()
    unsigned = {
        key: value
        for key, value in document.items()
        if key not in {"payload_sha256", "key_id", "signature"}
    }
    target = unsigned["workflow"]["steps"][0]["target"]
    model = target["locator"]["model"]
    target["locator"] = {
        "kind": "region_action_yolo",
        "model": model,
        "region_label": "daily_checkin_entrance",
        "region_minimum_confidence_bps": 4500,
        "action_label": "accent_pill_button",
        "require_unique": True,
    }

    signed = sign_portal_workflow_package(unsigned, signing_key())

    assert verify_portal_workflow_package(signed, signing_key())
    assert signed["workflow"]["steps"][0]["target"]["locator"]["kind"] == (
        "region_action_yolo"
    )

    target["locator"]["require_unique"] = False
    with pytest.raises(PortalWorkflowPackageError):
        sign_portal_workflow_package(unsigned, signing_key())


def test_yolo_locator_requires_explicit_roi_field_for_portal_compatibility() -> None:
    document = fixture_document()
    unsigned = {
        key: value
        for key, value in document.items()
        if key not in {"payload_sha256", "key_id", "signature"}
    }
    del unsigned["workflow"]["steps"][0]["target"]["locator"]["roi"]

    with pytest.raises(PortalWorkflowPackageError):
        sign_portal_workflow_package(unsigned, signing_key())


def test_schema_v2_signs_targetless_swipe_with_bounded_random_wait() -> None:
    signed = sign_portal_workflow_package(unsigned_v2_fixture(), signing_key())

    assert signed["schema_version"] == 2
    assert verify_portal_workflow_package(signed, signing_key())
    step = signed["workflow"]["steps"][0]
    assert step["action"] == "SWIPE_UP"
    assert "target" not in step
    assert step["wait_before"] == {
        "kind": "uniform_random_ms",
        "minimum_ms": 6000,
        "maximum_ms": 12000,
    }


def test_schema_v1_does_not_gain_v2_actions_or_wait_field() -> None:
    unsigned = unsigned_v2_fixture()
    unsigned["schema_version"] = 1

    with pytest.raises(PortalWorkflowPackageError):
        sign_portal_workflow_package(unsigned, signing_key())


@pytest.mark.parametrize(
    ("field_change", "message"),
    [
        ({"kind": "fixed_ms"}, "unsupported wait"),
        ({"minimum_ms": -1}, "minimum_ms"),
        ({"maximum_ms": 86400001}, "maximum_ms"),
        ({"minimum_ms": 13000, "maximum_ms": 12000}, "greater"),
    ],
)
def test_schema_v2_rejects_invalid_random_wait(field_change: dict, message: str) -> None:
    unsigned = unsigned_v2_fixture()
    unsigned["workflow"]["steps"][0]["wait_before"].update(field_change)

    with pytest.raises(PortalWorkflowPackageError, match=message):
        sign_portal_workflow_package(unsigned, signing_key())


def test_schema_v2_rejects_wait_on_non_swipe_and_target_on_swipe() -> None:
    document = fixture_document()
    unsigned = {
        key: value
        for key, value in document.items()
        if key not in {"payload_sha256", "key_id", "signature"}
    }
    unsigned["schema_version"] = 2
    unsigned["workflow"]["steps"][0]["wait_before"] = {
        "kind": "uniform_random_ms",
        "minimum_ms": 1000,
        "maximum_ms": 2000,
    }
    with pytest.raises(PortalWorkflowPackageError, match="SWIPE_UP"):
        sign_portal_workflow_package(unsigned, signing_key())

    swipe_with_target = unsigned_v2_fixture()
    swipe_with_target["workflow"]["steps"][0]["target"] = deepcopy(
        fixture_document()["workflow"]["steps"][0]["target"]
    )
    with pytest.raises(PortalWorkflowPackageError, match="must not declare target"):
        sign_portal_workflow_package(swipe_with_target, signing_key())


def test_service_publishes_immutable_package_without_invoke_route(tmp_path: Path) -> None:
    store = ControlPlaneStore(tmp_path / "control.db")
    publisher = StaticHttpsPackagePublisher(
        tmp_path / "public",
        "https://packages.example.test/droidrun",
    )
    service = ControlPlaneService(store, signing_key(), publisher)
    unsigned = {
        key: value
        for key, value in fixture_document().items()
        if key not in {"payload_sha256", "key_id", "signature"}
    }

    published = service.publish_portal_workflow_package(unsigned, actor="test")

    bundle_id = "daily-coins-v1-smoke"
    assert published["package_url"] == (
        f"https://packages.example.test/droidrun/workflow-packages/{bundle_id}.json"
    )
    assert service.verify_portal_workflow_package(bundle_id)
    assert store.get_portal_workflow_package(bundle_id) == published["document"]
    assert (tmp_path / "public" / "workflow-packages" / f"{bundle_id}.json").is_file()
    assert service.publish_portal_workflow_package(unsigned)["document"] == published["document"]

    conflicting = dict(unsigned)
    conflicting["channel"] = "beta"
    with pytest.raises(ValueError):
        service.publish_portal_workflow_package(conflicting)


def test_store_rejects_conflicting_immutable_bundle(tmp_path: Path) -> None:
    store = ControlPlaneStore(tmp_path / "control.db")
    document = fixture_document()
    assert store.save_portal_workflow_package(document)
    assert not store.save_portal_workflow_package(document)
    changed = dict(document)
    changed["channel"] = "beta"
    with pytest.raises(ConflictError):
        store.save_portal_workflow_package(changed)
