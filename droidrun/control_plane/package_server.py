"""Small read-only HTTP server for files in the configured package directory."""

from __future__ import annotations

import hmac
import json
import logging
import mimetypes
import re
import socket
import threading
from dataclasses import dataclass
from email.utils import formatdate
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO
from urllib.parse import unquote, urlsplit

from droidrun.control_plane.portal_sync import (
    InvalidSyncRequest,
    PortalSyncDispatcher,
)
from droidrun.control_plane.service import SyncUnavailableError

logger = logging.getLogger("droidrun")

_CHUNK_SIZE = 64 * 1024
_RANGE_PATTERN = re.compile(r"^bytes=(\d*)-(\d*)$")


@dataclass(frozen=True)
class PackageHttpBinding:
    """Address and URL path prefix derived from ``package_base_url``."""

    host: str
    port: int
    path_prefix: str


def package_http_binding(package_base_url: str) -> PackageHttpBinding | None:
    """Return a local HTTP binding, or ``None`` when TLS must be terminated elsewhere."""
    parsed = urlsplit(package_base_url)
    if parsed.scheme.lower() != "http":
        return None
    if not parsed.hostname:
        raise ValueError("package_base_url must include a host")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("package_base_url must not include user credentials")
    try:
        port = parsed.port if parsed.port is not None else 80
    except ValueError as error:
        raise ValueError("package_base_url contains an invalid port") from error
    path_prefix = unquote(parsed.path).rstrip("/")
    return PackageHttpBinding(
        host=parsed.hostname,
        port=port,
        path_prefix=path_prefix,
    )


class PackageFileServer:
    """Expose a directory beneath the path configured in ``package_base_url``.

    For example, ``http://127.0.0.1:8080/models`` serves
    ``package_root/model.onnx`` at ``/models/model.onnx``. Directory listings
    and hidden files are not exposed.
    """

    def __init__(
        self,
        package_root: str | Path,
        package_base_url: str,
        *,
        host: str | None = None,
        port: int | None = None,
        sync_callback: object | None = None,
        sync_dispatcher: PortalSyncDispatcher | None = None,
        enroll_callback: object | None = None,
        sync_authorizer: object | None = None,
        max_sync_request_bytes: int = 1024 * 1024,
    ) -> None:
        binding = package_http_binding(package_base_url)
        if binding is None:
            raise ValueError("PackageFileServer requires an http:// package_base_url")
        if host is not None:
            binding = PackageHttpBinding(host, binding.port, binding.path_prefix)
        if port is not None:
            binding = PackageHttpBinding(binding.host, port, binding.path_prefix)
        self.root = Path(package_root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.host = binding.host
        self.port = binding.port
        self.path_prefix = binding.path_prefix
        self.sync_callback = sync_callback
        self.sync_dispatcher = sync_dispatcher
        self.enroll_callback = enroll_callback
        self.sync_authorizer = sync_authorizer
        if max_sync_request_bytes <= 0:
            raise ValueError("max_sync_request_bytes must be positive")
        self.max_sync_request_bytes = max_sync_request_bytes
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @classmethod
    def from_public_url(
        cls,
        package_root: str | Path,
        package_base_url: str,
    ) -> PackageFileServer | None:
        """Create a server for an HTTP base URL; HTTPS remains externally served."""
        if package_http_binding(package_base_url) is None:
            return None
        return cls(package_root, package_base_url)

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        port = self.port
        authority = host if port == 80 else f"{host}:{port}"
        return f"http://{authority}{self.path_prefix}/"

    def start(self) -> str:
        if self._server is not None:
            return self.url
        server_type = ThreadingHTTPServer
        if ":" in self.host:

            class IPv6ThreadingHTTPServer(ThreadingHTTPServer):
                address_family = socket.AF_INET6

            server_type = IPv6ThreadingHTTPServer
        server = server_type(
            (self.host, self.port),
            _PackageRequestHandler,
        )
        server.daemon_threads = True
        server.package_file_server = self
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(
            target=server.serve_forever,
            name="droidrun-package-server",
            daemon=True,
        )
        self._thread.start()
        logger.info(
            "Serving package files from %s at %s",
            self.root,
            self.url,
        )
        return self.url

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.shutdown()
            server.server_close()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)

    def is_sync_path(self, request_target: str) -> bool:
        target_path = urlsplit(request_target).path
        try:
            decoded_path = unquote(target_path, errors="strict")
        except UnicodeDecodeError:
            return False
        return (
            decoded_path == self.path_prefix + "/sync"
            if self.path_prefix
            else decoded_path == "/sync"
        )

    def is_enroll_path(self, request_target: str) -> bool:
        target_path = urlsplit(request_target).path
        try:
            decoded_path = unquote(target_path, errors="strict")
        except UnicodeDecodeError:
            return False
        return (
            decoded_path == self.path_prefix + "/enroll"
            if self.path_prefix
            else decoded_path == "/enroll"
        )

    def resolve_file(self, request_target: str) -> Path | None:
        """Resolve a request path to a regular public file under ``root``."""
        target_path = urlsplit(request_target).path
        try:
            decoded_path = unquote(target_path, errors="strict")
        except UnicodeDecodeError:
            return None
        if not decoded_path.startswith("/"):
            return None

        if self.path_prefix:
            if decoded_path == self.path_prefix:
                return None
            prefix = self.path_prefix + "/"
            if not decoded_path.startswith(prefix):
                return None
            relative_path = decoded_path[len(prefix) :]
        else:
            relative_path = decoded_path[1:]

        if not relative_path or "\x00" in relative_path:
            return None
        parts = relative_path.split("/")
        if any(not part or part in {".", ".."} or part.startswith(".") for part in parts):
            return None
        candidate = self.root.joinpath(*parts).resolve(strict=False)
        try:
            candidate.relative_to(self.root)
        except ValueError:
            return None
        return candidate if candidate.is_file() else None


def _valid_installed_models(models: list[object]) -> bool:
    for item in models:
        if not isinstance(item, dict):
            return False
        app_id = item.get("appId")
        if app_id is not None and (not isinstance(app_id, str) or not app_id.strip()):
            return False
        for field in ("modelId", "version"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                return False
        engine = item.get("engine")
        if engine is not None and (not isinstance(engine, str) or not engine.strip()):
            return False
    return True


class _PackageRequestHandler(BaseHTTPRequestHandler):
    server_version = "DroidrunPackageServer/1.0"
    sys_version = ""

    @property
    def package_file_server(self) -> PackageFileServer:
        return self.server.package_file_server  # type: ignore[attr-defined,no-any-return]

    def do_GET(self) -> None:
        self._serve_file(send_body=True)

    def do_HEAD(self) -> None:
        if self.package_file_server.is_sync_path(self.path):
            self._handle_sync_head()
            return
        self._serve_file(send_body=False)

    def do_POST(self) -> None:
        if self.package_file_server.is_enroll_path(self.path):
            self._handle_enroll_post()
            return
        if not self.package_file_server.is_sync_path(self.path):
            self._send_json_error(HTTPStatus.NOT_FOUND, "not_found", "not found")
            return
        self._handle_sync_post()

    def _handle_enroll_post(self) -> None:
        content_type = self.headers.get("Content-Type", "")
        media_type, _, parameters = content_type.partition(";")
        charset = None
        for parameter in parameters.split(";"):
            key, separator, value = parameter.strip().partition("=")
            if separator and key.strip().lower() == "charset":
                charset = value.strip().strip('"').lower()
        if media_type.strip().lower() != "application/json" or charset not in {None, "utf-8"}:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length) if raw_length is not None else -1
        except ValueError:
            length = -1
        if length <= 0 or length > self.package_file_server.max_sync_request_bytes:
            status = (
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE
                if length > self.package_file_server.max_sync_request_bytes
                else HTTPStatus.BAD_REQUEST
            )
            self._send_json_error(
                status,
                "payload_too_large"
                if status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
                else "invalid_request",
                "invalid request",
            )
            return
        try:
            document = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if not isinstance(document, dict):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        device_id = document.get("deviceId")
        header_device_id = self.headers.get("X-Device-ID", "").strip()
        if (
            not isinstance(device_id, str)
            or not device_id.strip()
            or not hmac.compare_digest(header_device_id, device_id.strip())
        ):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        callback = self.package_file_server.enroll_callback
        if callback is None:
            self._send_json_error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "enrollment_unavailable",
                "enrollment unavailable",
            )
            return
        try:
            credential = callback(device_id.strip())
        except ValueError:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        except Exception:
            logger.exception("Device enrollment failed")
            self._send_json_error(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "internal_error",
                "internal error",
            )
            return
        if credential is None:
            self._send_json_error(
                HTTPStatus.CONFLICT,
                "device_already_enrolled",
                "device is already enrolled",
            )
            return
        self._send_json(
            HTTPStatus.OK,
            {"deviceId": credential["device_id"], "token": credential["token"]},
        )

    def _handle_sync_head(self) -> None:
        if not self._sync_authorized(self.headers.get("X-Device-ID", "").strip()):
            self._send_json_error(HTTPStatus.UNAUTHORIZED, "unauthorized", "unauthorized")
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _handle_sync_post(self) -> None:
        if not self._sync_authorized(self.headers.get("X-Device-ID", "").strip()):
            self._send_json_error(HTTPStatus.UNAUTHORIZED, "unauthorized", "unauthorized")
            return
        content_type = self.headers.get("Content-Type", "")
        media_type, _, parameters = content_type.partition(";")
        charset = None
        for parameter in parameters.split(";"):
            key, separator, value = parameter.strip().partition("=")
            if separator and key.strip().lower() == "charset":
                charset = value.strip().strip('"').lower()
        if media_type.strip().lower() != "application/json" or charset not in {None, "utf-8"}:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if self.headers.get("Transfer-Encoding") is not None:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        raw_content_length = self.headers.get("Content-Length")
        if raw_content_length is None:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        try:
            content_length = int(raw_content_length)
        except ValueError:
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if content_length <= 0:
            self._send_json_error(
                HTTPStatus.BAD_REQUEST, "invalid_request", "request body is required"
            )
            return
        if content_length > self.package_file_server.max_sync_request_bytes:
            self._send_json_error(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                "payload_too_large",
                "sync request is too large",
            )
            return
        try:
            raw_body = self.rfile.read(content_length)
            if len(raw_body) != content_length:
                raise ValueError("truncated body")
            document = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if not isinstance(document, dict):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        device_id = document.get("deviceId")
        header_device_id = self.headers.get("X-Device-ID", "").strip()
        if (
            not isinstance(device_id, str)
            or not device_id.strip()
            or not header_device_id
            or not hmac.compare_digest(header_device_id, device_id.strip())
        ):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if "protocolVersion" in document:
            dispatcher = self.package_file_server.sync_dispatcher
            if dispatcher is None:
                self._send_json_error(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "sync_unavailable",
                    "sync unavailable",
                )
                return
            try:
                result = dispatcher.dispatch(document)
            except InvalidSyncRequest:
                self._send_json_error(
                    HTTPStatus.BAD_REQUEST,
                    "invalid_request",
                    "invalid request",
                )
                return
            except Exception:
                logger.exception("Versioned Portal sync failed")
                self._send_json_error(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    "internal_error",
                    "internal error",
                )
                return
            self._send_json(HTTPStatus.OK, result)
            return
        resolution = document.get("resolution")
        models = document.get("models")
        if not isinstance(resolution, dict) or not isinstance(models, list):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        width = resolution.get("width")
        height = resolution.get("height")
        if (
            isinstance(width, bool)
            or isinstance(height, bool)
            or not isinstance(width, int)
            or not isinstance(height, int)
            or width <= 0
            or height <= 0
        ):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        if not _valid_installed_models(models):
            self._send_json_error(HTTPStatus.BAD_REQUEST, "invalid_request", "invalid request")
            return
        callback = self.package_file_server.sync_callback
        if callback is None:
            self._send_json_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "sync_unavailable", "sync unavailable"
            )
            return
        try:
            result = callback(width, height, models)
        except SyncUnavailableError:
            logger.exception("Model sync state is unavailable")
            self._send_json_error(
                HTTPStatus.SERVICE_UNAVAILABLE, "sync_unavailable", "sync unavailable"
            )
            return
        except Exception:
            logger.exception("Model sync callback failed")
            self._send_json_error(
                HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "internal error"
            )
            return
        self._send_json(HTTPStatus.OK, result)

    def _sync_authorized(self, device_id: str = "") -> bool:
        authorization = self.headers.get("Authorization", "")
        prefix = "Bearer "
        if not authorization.startswith(prefix) or not device_id:
            return False
        token = authorization[len(prefix) :]
        if not token:
            return False
        authorizer = self.package_file_server.sync_authorizer
        if authorizer is None:
            return False
        return bool(authorizer(device_id, token))  # type: ignore[operator]

    def _send_json(self, status: HTTPStatus, document: dict[str, object]) -> None:
        body = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json_error(self, status: HTTPStatus, code: str, message: str) -> None:
        self._send_json(status, {"error": {"code": code, "message": message}})

    def log_message(self, format: str, *args: object) -> None:
        logger.debug(
            "Package server: %s - %s",
            self.address_string(),
            format % args,
        )

    def _serve_file(self, *, send_body: bool) -> None:
        path = self.package_file_server.resolve_file(self.path)
        if path is None:
            self._send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            source = path.open("rb")
        except OSError:
            self._send_error(HTTPStatus.NOT_FOUND)
            return
        with source:
            stat = path.stat()
            size = stat.st_size
            range_requested = self.headers.get("Range") is not None
            byte_range = self._parse_range(size)
            if byte_range is None and range_requested:
                self._send_range_not_satisfiable(size)
                return
            start, end = byte_range if byte_range is not None else (0, size - 1)
            content_length = max(0, end - start + 1)
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_response(HTTPStatus.PARTIAL_CONTENT if range_requested else HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(content_length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Last-Modified", formatdate(stat.st_mtime, usegmt=True))
            self.send_header("X-Content-Type-Options", "nosniff")
            if range_requested:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if not send_body or content_length == 0:
                return
            source.seek(start)
            try:
                self._copy_response(source, content_length)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _parse_range(self, size: int) -> tuple[int, int] | None:
        header = self.headers.get("Range")
        if header is None:
            return (0, size - 1) if size else (0, -1)
        match = _RANGE_PATTERN.fullmatch(header.strip())
        if match is None or size == 0:
            return None
        start_text, end_text = match.groups()
        if not start_text and not end_text:
            return None
        if not start_text:
            suffix_length = int(end_text)
            if suffix_length <= 0:
                return None
            start = max(0, size - suffix_length)
            return start, size - 1
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
        if start >= size or end < start:
            return None
        return start, min(end, size - 1)

    def _copy_response(self, source: BinaryIO, remaining: int) -> None:
        while remaining:
            chunk = source.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                return
            self.wfile.write(chunk)
            remaining -= len(chunk)

    def _send_error(self, status: HTTPStatus) -> None:
        body = f"{status.value} {status.phrase}\n".encode("ascii")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_range_not_satisfiable(self, size: int) -> None:
        body = b"Requested range not satisfiable\n"
        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
