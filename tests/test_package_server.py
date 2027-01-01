from __future__ import annotations

import http.client
import json
from pathlib import Path

import pytest

from droidrun.control_plane.package_server import (
    PackageFileServer,
    package_http_binding,
)
from droidrun.control_plane.portal_sync import (
    PortalSyncDispatcher,
    SyncSectionUnavailable,
)


def request(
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
        body = response.read()
        return (
            response.status,
            {key.lower(): value for key, value in response.getheaders()},
            body,
        )
    finally:
        connection.close()


def _device_authorizer(
    token: str = "sync-secret",
    device_id: str = "device-1",
) -> object:
    return lambda supplied_device, supplied_token: (
        supplied_device == device_id and supplied_token == token
    )


def test_http_binding_uses_base_url_host_port_and_path_prefix() -> None:
    binding = package_http_binding("http://127.0.0.1:8080/custom/models/")

    assert binding is not None
    assert binding.host == "127.0.0.1"
    assert binding.port == 8080
    assert binding.path_prefix == "/custom/models"
    assert package_http_binding("https://packages.example.test/droidrun") is None


def test_package_server_maps_configured_prefix_to_package_root(tmp_path: Path) -> None:
    (tmp_path / "model.onnx").write_bytes(b"0123456789")
    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
    )
    server.start()
    try:
        status, headers, body = request(server.port, "GET", "/models/model.onnx")

        assert status == 200
        assert body == b"0123456789"
        assert headers["content-length"] == "10"
        assert headers["accept-ranges"] == "bytes"

        status, headers, body = request(server.port, "HEAD", "/models/model.onnx")

        assert status == 200
        assert body == b""
        assert headers["content-length"] == "10"
    finally:
        server.stop()


@pytest.mark.parametrize(
    ("range_header", "expected_status", "expected_range", "expected_body"),
    [
        ("bytes=2-5", 206, "bytes 2-5/10", b"2345"),
        ("bytes=7-", 206, "bytes 7-9/10", b"789"),
        ("bytes=-3", 206, "bytes 7-9/10", b"789"),
        ("bytes=20-30", 416, "bytes */10", b"Requested range not satisfiable\n"),
    ],
)
def test_package_server_supports_single_byte_ranges(
    tmp_path: Path,
    range_header: str,
    expected_status: int,
    expected_range: str,
    expected_body: bytes,
) -> None:
    (tmp_path / "model.onnx").write_bytes(b"0123456789")
    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1:8080/models",
        host="127.0.0.1",
        port=0,
    )
    server.start()
    try:
        status, headers, body = request(
            server.port,
            "GET",
            "/models/model.onnx",
            headers={"Range": range_header},
        )

        assert status == expected_status
        assert headers["content-range"] == expected_range
        assert body == expected_body
    finally:
        server.stop()


@pytest.mark.parametrize(
    "target",
    [
        "/model.onnx",
        "/models/",
        "/models/../secret.txt",
        "/models/%2e%2e/secret.txt",
        "/models/.hidden",
        "/models/nested//model.onnx",
    ],
)
def test_package_server_rejects_paths_outside_public_files(
    tmp_path: Path,
    target: str,
) -> None:
    package_root = tmp_path / "public"
    package_root.mkdir()
    (package_root / "model.onnx").write_bytes(b"public")
    (package_root / ".hidden").write_bytes(b"hidden")
    (tmp_path / "secret.txt").write_bytes(b"secret")
    server = PackageFileServer(
        package_root,
        "http://127.0.0.1:8080/models",
        host="127.0.0.1",
        port=0,
    )
    server.start()
    try:
        status, _, body = request(server.port, "GET", target)

        assert status == 404
        assert b"model.onnx" not in body
    finally:
        server.stop()


def test_package_server_does_not_follow_symlinks_outside_root(tmp_path: Path) -> None:
    package_root = tmp_path / "public"
    package_root.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    try:
        (package_root / "model.onnx").symlink_to(secret)
    except OSError:
        pytest.skip("symbolic links are unavailable on this platform")
    server = PackageFileServer(
        package_root,
        "http://127.0.0.1:8080/models",
        host="127.0.0.1",
        port=0,
    )
    server.start()
    try:
        status, _, body = request(server.port, "GET", "/models/model.onnx")

        assert status == 404
        assert body != b"secret"
    finally:
        server.stop()


def test_sync_post_returns_zero_or_one_bundle_and_head_has_no_side_effect(tmp_path: Path) -> None:
    calls = []

    def sync_callback(
        width: int, height: int, models: list[dict[str, object]]
    ) -> dict[str, object]:
        calls.append((width, height, models))
        if len(models) == 0:
            return {"bundles": []}
        return {
            "bundles": [
                {
                    "bundleId": "portrait_416x896-v1",
                    "url": "https://packages.example.test/model-bundles/portrait_416x896-v1.json",
                }
            ]
        }

    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
        sync_callback=sync_callback,
        sync_authorizer=_device_authorizer(),
    )
    server.start()
    try:
        payload = '{"deviceId":"device-1","resolution":{"width":416,"height":896},"models":[]}'
        status, _, body = request(
            server.port,
            "POST",
            "/models/sync",
            headers={
                "Authorization": "Bearer sync-secret",
                "Content-Type": "application/json; charset=utf-8",
                "X-Device-ID": "device-1",
            },
            body=payload,
        )
        assert status == 200
        assert body == b'{"bundles":[]}'

        status, _, body = request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={
                "Authorization": "Bearer sync-secret",
                "X-Device-ID": "device-1",
            },
        )
        assert status == 204
        assert body == b""
        assert len(calls) == 1

        payload = '{"deviceId":"device-1","resolution":{"width":416,"height":896},"models":[{"appId":"douyin","modelId":"douyin__portrait_416x896","version":"1.0.0","engine":"onnxruntime"}]}'
        status, _, body = request(
            server.port,
            "POST",
            "/models/sync",
            headers={
                "Authorization": "Bearer sync-secret",
                "Content-Type": "application/json; charset=utf-8",
                "X-Device-ID": "device-1",
            },
            body=payload,
        )
        assert status == 200
        assert b'"bundleId":"portrait_416x896-v1"' in body
        assert len(calls) == 2
    finally:
        server.stop()


def test_versioned_sync_dispatches_multiple_sections_and_isolates_unavailable_section(
    tmp_path: Path,
) -> None:
    dispatcher = PortalSyncDispatcher()
    dispatcher.register(
        "vision.models",
        schema_version=1,
        handler=lambda data: {
            "bundles": [{"bundleId": "models-1"}] if data["models"] == [] else []
        },
    )

    def workflows(_: object) -> dict[str, object]:
        raise SyncSectionUnavailable("workflow_catalog_unavailable")

    dispatcher.register("portal.workflows", schema_version=1, handler=workflows)
    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
        sync_dispatcher=dispatcher,
        sync_authorizer=_device_authorizer(),
    )
    server.start()
    try:
        payload = {
            "protocolVersion": 2,
            "requestId": "request-1",
            "deviceId": "device-1",
            "sections": {
                "vision.models": {
                    "schemaVersion": 1,
                    "data": {"resolution": {"width": 416, "height": 896}, "models": []},
                },
                "portal.workflows": {"schemaVersion": 1, "data": {"installed": []}},
                "future.section": {"schemaVersion": 1, "data": {}},
            },
        }
        status, _, body = request(
            server.port,
            "POST",
            "/models/sync",
            headers={
                "Authorization": "Bearer sync-secret",
                "Content-Type": "application/json; charset=utf-8",
                "X-Device-ID": "device-1",
            },
            body=json.dumps(payload),
        )
        response = json.loads(body)

        assert status == 200
        assert response["requestId"] == "request-1"
        assert response["sections"]["vision.models"]["status"] == "ok"
        assert response["sections"]["portal.workflows"] == {
            "schemaVersion": 1,
            "status": "unavailable",
            "reason": "workflow_catalog_unavailable",
        }
        assert response["sections"]["future.section"]["status"] == "unsupported"
    finally:
        server.stop()


def _sync_server(tmp_path: Path, calls: list[object], **kwargs: object) -> PackageFileServer:
    def sync_callback(
        width: int, height: int, models: list[dict[str, object]]
    ) -> dict[str, object]:
        calls.append((width, height, models))
        return {"bundles": []}

    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
        sync_callback=sync_callback,
        sync_authorizer=_device_authorizer(),
        **kwargs,
    )
    server.start()
    return server


def test_sync_requires_device_bound_token_device_id_and_json_content_type(tmp_path: Path) -> None:
    calls: list[object] = []
    server = _sync_server(tmp_path, calls)
    valid_body = {
        "deviceId": "device-1",
        "resolution": {"width": 416, "height": 896},
        "models": [],
    }
    base_headers = {
        "Authorization": "Bearer sync-secret",
        "Content-Type": "application/json; charset=utf-8",
        "X-Device-ID": "device-1",
    }
    try:
        cases = [
            ({**base_headers, "Authorization": "Bearer wrong"}, valid_body, 401),
            ({**base_headers, "Authorization": "Basic abc"}, valid_body, 401),
            ({k: v for k, v in base_headers.items() if k != "X-Device-ID"}, valid_body, 401),
            (base_headers, {**valid_body, "deviceId": "other"}, 400),
            ({**base_headers, "Content-Type": "text/plain"}, valid_body, 400),
            (base_headers, {**valid_body, "models": [{"appId": 4}]}, 400),
            (base_headers, {**valid_body, "resolution": {"width": 0, "height": 896}}, 400),
        ]
        for headers, body, expected in cases:
            import json as _json

            status, _, _ = request(
                server.port,
                "POST",
                "/models/sync",
                headers=headers,
                body=_json.dumps(body),
            )
            assert status == expected, (headers, body)
        assert calls == []
    finally:
        server.stop()


def test_sync_rejects_payload_over_configured_limit(tmp_path: Path) -> None:
    calls: list[object] = []
    server = _sync_server(tmp_path, calls, max_sync_request_bytes=32)
    try:
        status, _, body = request(
            server.port,
            "POST",
            "/models/sync",
            headers={
                "Authorization": "Bearer sync-secret",
                "Content-Type": "application/json; charset=utf-8",
                "X-Device-ID": "device-1",
            },
            body='{"deviceId":"device-1","resolution":{"width":416,"height":896},"models":[]}',
        )
        assert status == 413
        assert b'"payload_too_large"' in body
        assert calls == []
    finally:
        server.stop()


def test_package_server_root_url_maps_directly_to_package_root(tmp_path: Path) -> None:
    (tmp_path / "model.onnx").write_bytes(b"model")
    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/",
        host="127.0.0.1",
        port=0,
    )
    server.start()
    try:
        status, _, body = request(server.port, "GET", "/model.onnx")

        assert status == 200
        assert body == b"model"
    finally:
        server.stop()


def test_device_sync_authorizer_binds_token_to_header_device_id(tmp_path: Path) -> None:
    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
        sync_authorizer=lambda device_id, token: device_id == "device-1" and token == "token-1",
    )
    server.start()
    try:
        status, _, _ = request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={"Authorization": "Bearer token-1", "X-Device-ID": "device-1"},
        )
        assert status == 204

        wrong_device, _, _ = request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={"Authorization": "Bearer token-1", "X-Device-ID": "device-2"},
        )
        missing_device, _, _ = request(
            server.port,
            "HEAD",
            "/models/sync",
            headers={"Authorization": "Bearer token-1"},
        )
        assert wrong_device == 401
        assert missing_device == 401
    finally:
        server.stop()


def test_sync_fails_closed_when_no_device_authorizer_is_configured(tmp_path: Path) -> None:
    server = PackageFileServer(
        tmp_path,
        "http://127.0.0.1/models",
        host="127.0.0.1",
        port=0,
    )
    server.start()
    try:
        headers = {
            "Authorization": "Bearer any-token",
            "Content-Type": "application/json; charset=utf-8",
            "X-Device-ID": "device-1",
        }
        head_status, _, _ = request(
            server.port,
            "HEAD",
            "/models/sync",
            headers=headers,
        )
        post_status, _, _ = request(
            server.port,
            "POST",
            "/models/sync",
            headers=headers,
            body='{"deviceId":"device-1","resolution":{"width":1,"height":1},"models":[]}',
        )
        assert head_status == 401
        assert post_status == 401
    finally:
        server.stop()
