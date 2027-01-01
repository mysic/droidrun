from __future__ import annotations

import http.client
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from droidrun.control_plane.package_server import PackageFileServer
from droidrun.control_plane.publisher import StaticHttpsPackagePublisher
from droidrun.control_plane.service import ControlPlaneService
from droidrun.control_plane.signing import SigningKey
from droidrun.control_plane.store import ControlPlaneStore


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


def _request(
    port: int,
    method: str,
    target: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request(method, target, body=body, headers=headers or {})
        response = connection.getresponse()
        response_body = response.read()
        return (
            response.status,
            {key.lower(): value for key, value in response.getheaders()},
            response_body,
        )
    finally:
        connection.close()


def _json_headers(device_id: str, *, token: str | None = None) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "X-Device-ID": device_id,
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def test_sync_token_is_unique_per_device_and_stored_only_as_digest(tmp_path: Path) -> None:
    service = _service(tmp_path)

    first = service.enroll_device_sync_token("device-1", actor="test")
    second = service.enroll_device_sync_token("device-2", actor="test")
    assert first is not None
    assert second is not None

    assert first["token"] != second["token"]
    assert service.authenticate_device_sync_token("device-1", first["token"])
    assert service.authenticate_device_sync_token("device-2", second["token"])
    assert not service.authenticate_device_sync_token("device-1", second["token"])
    assert not service.authenticate_device_sync_token("device-2", first["token"])
    stored = service.store.get_device_sync_token_digest("device-1")
    assert stored is not None
    assert stored != first["token"]
    assert len(stored) == 64


def test_repeat_enrollment_is_rejected_and_revocation_allows_recovery(tmp_path: Path) -> None:
    service = _service(tmp_path)
    original = service.enroll_device_sync_token("device-1")
    assert original is not None
    original_token = original["token"]

    assert service.enroll_device_sync_token("device-1") is None
    assert service.authenticate_device_sync_token("device-1", original_token)

    service.revoke_device_sync_token("device-1", actor="test")
    assert not service.authenticate_device_sync_token("device-1", original_token)
    replacement = service.enroll_device_sync_token("device-1")
    assert replacement is not None
    assert replacement["token"] != original_token
    assert service.authenticate_device_sync_token("device-1", replacement["token"])

    service.revoke_device_sync_token("device-1", actor="test")
    assert not service.authenticate_device_sync_token("device-1", replacement["token"])
    with pytest.raises(ValueError):
        service.revoke_device_sync_token("device-1")
    assert not service.authenticate_device_sync_token("missing", "anything")


def test_http_enrollment_issues_token_once_and_gates_sync_head_and_post(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    calls: list[object] = []

    def sync_callback(
        width: int,
        height: int,
        models: list[dict[str, object]],
    ) -> dict[str, object]:
        calls.append((width, height, models))
        return {"bundles": []}

    server = PackageFileServer(
        tmp_path / "public",
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
        sync_callback=sync_callback,
        sync_authorizer=service.authenticate_device_sync_token,
        enroll_callback=service.enroll_device_sync_token,
    )
    server.start()
    try:
        status, _, _ = _request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={"X-Device-ID": "device-1"},
        )
        assert status == 401
        status, _, _ = _request(
            server.port,
            "POST",
            "/models/sync",
            headers=_json_headers("device-1"),
            body='{"deviceId":"device-1","resolution":{"width":416,"height":896},"models":[]}',
        )
        assert status == 401
        assert calls == []

        enrollment_body = '{"deviceId":"device-1"}'
        status, _, body = _request(
            server.port,
            "POST",
            "/models/enroll",
            headers=_json_headers("device-1"),
            body=enrollment_body,
        )
        assert status == 200
        first_token = json.loads(body)["token"]
        assert service.store.get_device_sync_token_digest("device-1") != first_token

        status, _, body = _request(
            server.port,
            "POST",
            "/models/enroll",
            headers=_json_headers("device-1"),
            body=enrollment_body,
        )
        assert status == 409
        assert json.loads(body)["error"]["code"] == "device_already_enrolled"
        assert service.authenticate_device_sync_token("device-1", first_token)

        status, _, _ = _request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={
                "Authorization": "Bearer wrong",
                "X-Device-ID": "device-1",
            },
        )
        assert status == 401
        status, _, _ = _request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={
                "Authorization": f"Bearer {first_token}",
                "X-Device-ID": "device-2",
            },
        )
        assert status == 401
        status, _, _ = _request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={
                "Authorization": f"Bearer {first_token}",
                "X-Device-ID": "device-1",
            },
        )
        assert status == 204

        status, _, body = _request(
            server.port,
            "POST",
            "/models/sync",
            headers=_json_headers("device-1", token=first_token),
            body='{"deviceId":"device-1","resolution":{"width":416,"height":896},"models":[]}',
        )
        assert status == 200
        assert body == b'{"bundles":[]}'
        assert len(calls) == 1

        service.revoke_device_sync_token("device-1", actor="test")
        status, _, _ = _request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={
                "Authorization": f"Bearer {first_token}",
                "X-Device-ID": "device-1",
            },
        )
        assert status == 401

        status, _, body = _request(
            server.port,
            "POST",
            "/models/enroll",
            headers=_json_headers("device-1"),
            body=enrollment_body,
        )
        assert status == 200
        replacement_token = json.loads(body)["token"]
        assert replacement_token != first_token
        status, _, _ = _request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={
                "Authorization": f"Bearer {replacement_token}",
                "X-Device-ID": "device-1",
            },
        )
        assert status == 204
    finally:
        server.stop()


def test_http_enrollment_validates_identity_content_type_and_size(tmp_path: Path) -> None:
    service = _service(tmp_path)
    server = PackageFileServer(
        tmp_path / "public",
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
        enroll_callback=service.enroll_device_sync_token,
        max_sync_request_bytes=512,
    )
    server.start()
    try:
        valid_body = '{"deviceId":"device-1"}'
        cases = [
            (_json_headers("device-2"), valid_body, 400),
            (
                {"Content-Type": "text/plain", "X-Device-ID": "device-1"},
                valid_body,
                400,
            ),
            (_json_headers("device-1"), "not-json", 400),
            (
                _json_headers("x" * 257),
                json.dumps({"deviceId": "x" * 257}),
                400,
            ),
        ]
        for headers, body, expected in cases:
            status, _, _ = _request(
                server.port,
                "POST",
                "/models/enroll",
                headers=headers,
                body=body,
            )
            assert status == expected, body
        assert not service.authenticate_device_sync_token("device-1", "anything")

        oversized_body = json.dumps({"deviceId": "d" * 600})
        status, _, _ = _request(
            server.port,
            "POST",
            "/models/enroll",
            headers=_json_headers("d" * 600),
            body=oversized_body,
        )
        assert status == 413
    finally:
        server.stop()
