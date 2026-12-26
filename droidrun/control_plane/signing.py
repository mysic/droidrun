"""Ed25519 signing and canonical serialization for release bundles."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def release_payload(release: Mapping[str, Any]) -> dict[str, Any]:
    """Return the fields covered by the workflow release signature."""
    return {
        "bundle_id": release["bundle_id"],
        "workflow": release["workflow"],
        "models": release["models"],
        "channel": release["channel"],
        "rollout_percent": release["rollout_percent"],
        "created_at": release["created_at"],
    }


def model_bundle_payload(bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Return the complete canonical payload covered by a model Bundle signature."""
    return {
        "schema_version": bundle["schema_version"],
        "bundle_type": bundle["bundle_type"],
        "bundle_id": bundle["bundle_id"],
        "aspect_bucket": bundle["aspect_bucket"],
        "created_at": bundle["created_at"],
        "models": bundle["models"],
    }


class SigningKey:
    """Local Ed25519 key used to sign and verify published bundles."""

    def __init__(self, private_key: Ed25519PrivateKey) -> None:
        self._private_key = private_key
        self._public_key = private_key.public_key()
        public_raw = self._public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self.key_id = hashlib.sha256(public_raw).hexdigest()[:16]

    @classmethod
    def generate(cls) -> "SigningKey":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def load_or_create(cls, path: str | Path) -> "SigningKey":
        key_path = Path(path).expanduser()
        if key_path.exists():
            raw = json.loads(key_path.read_text(encoding="utf-8"))
            if raw.get("algorithm") != "ed25519":
                raise ValueError("unsupported signing key algorithm")
            private_key = Ed25519PrivateKey.from_private_bytes(
                base64.urlsafe_b64decode(raw["private_key"])
            )
            return cls(private_key)

        key = cls.generate()
        key_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        private_raw = key._private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        payload = {
            "algorithm": "ed25519",
            "key_id": key.key_id,
            "private_key": base64.urlsafe_b64encode(private_raw).decode("ascii"),
        }
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{key_path.name}.",
            dir=key_path.parent,
        )
        temporary_path = Path(temporary_name)
        try:
            os.chmod(temporary_path, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(payload, output, sort_keys=True)
                output.write("\n")
            os.replace(temporary_path, key_path)
        finally:
            temporary_path.unlink(missing_ok=True)
        return key

    def sign(self, payload: Mapping[str, Any]) -> tuple[str, str]:
        encoded = canonical_json(payload)
        signature = self._private_key.sign(encoded)
        digest = hashlib.sha256(encoded).hexdigest()
        return base64.urlsafe_b64encode(signature).decode("ascii"), digest

    def verify(
        self,
        payload: Mapping[str, Any],
        signature: str,
        expected_digest: str,
    ) -> bool:
        encoded = canonical_json(payload)
        digest = hashlib.sha256(encoded).hexdigest()
        if digest != expected_digest:
            return False
        try:
            self._public_key.verify(
                base64.urlsafe_b64decode(signature),
                encoded,
            )
        except (InvalidSignature, ValueError):
            return False
        return True

    def public_key_bytes(self) -> bytes:
        return self._public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )


def verify_release_document(document: Mapping[str, Any], signing_key: SigningKey) -> bool:
    if document.get("key_id") != signing_key.key_id:
        return False
    signature = document.get("signature")
    digest = document.get("payload_sha256")
    if not isinstance(signature, str) or not isinstance(digest, str):
        return False
    return signing_key.verify(release_payload(document), signature, digest)
