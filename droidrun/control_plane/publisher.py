"""Static HTTP(S) package publisher used instead of WebSocket model pushes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping, Protocol
from urllib.parse import urljoin, urlparse


class PackagePublisher(Protocol):
    def publish(self, bundle_id: str, document: Mapping[str, Any]) -> str: ...


class StaticHttpsPackagePublisher:
    """Write signed bundles for an HTTP(S) reverse proxy or CDN to serve.

    TLS termination and object-storage synchronization are deployment concerns.
    The control plane only writes immutable, signed JSON documents and returns
    their configured public URL.
    """

    def __init__(self, root: str | Path, public_base_url: str) -> None:
        parsed = urlparse(public_base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("public package base URL must use http:// or https://")
        if parsed.query or parsed.fragment:
            raise ValueError("public package base URL must not include a query or fragment")
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/") + "/"

    def url_for(self, bundle_id: str) -> str:
        return urljoin(self.public_base_url, f"releases/{bundle_id}.json")

    def status_url_for(self, bundle_id: str) -> str:
        return urljoin(self.public_base_url, f"status/{bundle_id}.json")

    def model_url_for(
        self,
        model_id: str,
        version: str,
        filename: str = "model.onnx",
    ) -> str:
        return urljoin(
            self.public_base_url,
            f"models/{model_id}/{version}/{filename}",
        )

    def model_bundle_url_for(self, bundle_id: str) -> str:
        return urljoin(self.public_base_url, f"model-bundles/{bundle_id}.json")

    def workflow_package_url_for(self, bundle_id: str) -> str:
        return urljoin(self.public_base_url, f"workflow-packages/{bundle_id}.json")

    def publish_model_zip(self, model_id: str, version: str, source: Path) -> str:
        destination = self.root / "models" / model_id / version / "model-package.zip"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            existing = destination.read_bytes()
            incoming = source.read_bytes()
            if existing != incoming:
                raise FileExistsError("published model zip already exists with different content")
            return self.model_url_for(model_id, version, "model-package.zip")

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as output:
                with source.open("rb") as source_file:
                    while True:
                        chunk = source_file.read(64 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temporary_path, destination)
            except FileExistsError:
                existing = destination.read_bytes()
                incoming = source.read_bytes()
                if existing != incoming:
                    raise FileExistsError("published model zip already exists with different content") from None
        finally:
            temporary_path.unlink(missing_ok=True)
        return self.model_url_for(model_id, version, "model-package.zip")

    def publish_model_bundle(self, bundle_id: str, document: Mapping[str, Any]) -> str:
        destination = self.root / "model-bundles" / f"{bundle_id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            try:
                existing = json.loads(destination.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise FileExistsError("published model bundle is unreadable") from error
            if existing != dict(document):
                raise FileExistsError("model bundle is immutable and already exists")
            return self.model_bundle_url_for(bundle_id)

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, ensure_ascii=False, indent=2, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temporary_path, destination)
            except FileExistsError:
                existing = json.loads(destination.read_text(encoding="utf-8"))
                if existing != dict(document):
                    raise FileExistsError("model bundle is immutable and already exists") from None
        finally:
            temporary_path.unlink(missing_ok=True)
        return self.model_bundle_url_for(bundle_id)

    def publish_workflow_package(self, bundle_id: str, document: Mapping[str, Any]) -> str:
        destination = self.root / "workflow-packages" / f"{bundle_id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            try:
                existing = json.loads(destination.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise FileExistsError("published workflow package is unreadable") from error
            if existing != dict(document):
                raise FileExistsError(
                    "workflow package is immutable and already exists with different content"
                )
            return self.workflow_package_url_for(bundle_id)

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, ensure_ascii=False, indent=2, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temporary_path, destination)
            except FileExistsError:
                existing = json.loads(destination.read_text(encoding="utf-8"))
                if existing != dict(document):
                    raise FileExistsError(
                        "workflow package is immutable and already exists with different content"
                    ) from None
        finally:
            temporary_path.unlink(missing_ok=True)
        return self.workflow_package_url_for(bundle_id)

    def publish(self, bundle_id: str, document: Mapping[str, Any]) -> str:
        destination = self.root / "releases" / f"{bundle_id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            try:
                existing = json.loads(destination.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise FileExistsError(
                    f"published package {bundle_id} is unreadable"
                ) from error
            if existing != dict(document):
                raise FileExistsError(
                    f"published package {bundle_id} is immutable and already exists"
                )
            return self.url_for(bundle_id)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, ensure_ascii=False, indent=2, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            try:
                os.link(temporary_path, destination)
            except FileExistsError:
                existing = json.loads(destination.read_text(encoding="utf-8"))
                if existing != dict(document):
                    raise FileExistsError(
                        f"published package {bundle_id} is immutable and already exists"
                    ) from None
        finally:
            temporary_path.unlink(missing_ok=True)
        return self.url_for(bundle_id)

    def publish_status(self, bundle_id: str, document: Mapping[str, Any]) -> str:
        """Publish signed lifecycle status without changing the immutable bundle."""
        destination = self.root / "status" / f"{bundle_id}.json"
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{destination.name}.",
            dir=destination.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(document, output, ensure_ascii=False, indent=2, sort_keys=True)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary_path, destination)
        finally:
            temporary_path.unlink(missing_ok=True)
        return self.status_url_for(bundle_id)
