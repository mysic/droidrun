from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from droidrun.control_plane import cli as control_cli
from droidrun.control_plane.publisher import StaticHttpsPackagePublisher
from droidrun.control_plane.service import ControlPlaneService
from droidrun.control_plane.signing import SigningKey
from droidrun.control_plane.store import ConflictError, ControlPlaneStore

FIXTURE = Path(__file__).parent / "fixtures" / "portal_workflow_package.json"


def _service(tmp_path: Path) -> ControlPlaneService:
    key = SigningKey(Ed25519PrivateKey.from_private_bytes(bytes(range(32))))
    return ControlPlaneService(
        ControlPlaneStore(tmp_path / "control.db"),
        key,
        StaticHttpsPackagePublisher(
            tmp_path / "public",
            "https://packages.example.test/droidrun",
        ),
    )


def _unsigned(*, bundle_id: str | None = None, version: str | None = None) -> dict:
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    unsigned = {
        key: value
        for key, value in document.items()
        if key not in {"payload_sha256", "key_id", "signature"}
    }
    if bundle_id is not None:
        unsigned["bundle_id"] = bundle_id
    if version is not None:
        unsigned["workflow"]["version"] = version
    return unsigned


def test_publish_does_not_select_and_explicit_selection_is_current(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    published = service.publish_portal_workflow_package(_unsigned(), actor="publisher")
    bundle_id = published["document"]["bundle_id"]

    assert service.sync_portal_workflows([])["workflows"] == []

    selected = service.select_portal_workflow_package(bundle_id, actor="delivery")

    assert selected["bundle_id"] == bundle_id
    assert service.sync_portal_workflows([]) == {
        "workflows": [
            {
                "bundleId": bundle_id,
                "workflowId": "daily-coins",
                "version": "1.0.0",
                "name": "Daily coins sign in",
                "url": published["package_url"],
            }
        ]
    }


def test_selecting_new_version_replaces_current_and_reconciles_installed_identity(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    service.publish_portal_workflow_package(_unsigned(bundle_id="coins-v1"))
    second = service.publish_portal_workflow_package(
        _unsigned(bundle_id="coins-v2", version="2.0.0")
    )
    service.select_portal_workflow_package("coins-v1")

    service.select_portal_workflow_package("coins-v2")

    current = service.sync_portal_workflows([])["workflows"]
    assert [item["bundleId"] for item in current] == ["coins-v2"]
    assert current[0]["url"] == second["package_url"]
    installed = [{"workflowId": "daily-coins", "version": "2.0.0", "bundleId": "coins-v2"}]
    reconciliation = service.sync_portal_workflows(installed)["workflows"]
    assert [item["bundleId"] for item in reconciliation] == ["coins-v2"]
    # Selecting an older published package is an explicit rollback.
    service.select_portal_workflow_package("coins-v1")
    assert service.sync_portal_workflows([])["workflows"][0]["bundleId"] == "coins-v1"


def test_select_rejects_unknown_and_tampered_packages(tmp_path: Path) -> None:
    service = _service(tmp_path)
    with pytest.raises(ValueError):
        service.select_portal_workflow_package("missing")

    published = service.publish_portal_workflow_package(_unsigned())
    bundle_id = published["document"]["bundle_id"]
    tampered = dict(published["document"])
    tampered["workflow"] = {**tampered["workflow"], "name": "tampered"}
    with pytest.raises(ConflictError):
        service.store.save_portal_workflow_package(tampered)
    assert service.verify_portal_workflow_package(bundle_id)


def test_cli_selects_published_workflow_package(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    published = service.publish_portal_workflow_package(_unsigned())
    bundle_id = published["document"]["bundle_id"]
    monkeypatch.setattr(control_cli, "create_default_service", lambda: service)

    result = CliRunner().invoke(
        control_cli.workflow_package_group,
        ["select", bundle_id],
    )

    assert result.exit_code == 0, result.output
    assert bundle_id in result.output
    assert service.sync_portal_workflows([])["workflows"][0]["bundleId"] == bundle_id
