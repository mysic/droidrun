"""Application service exposing the backend control-plane use cases."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping
from uuid import uuid4

from droidrun.control_plane.configuration import load_control_plane_config
from droidrun.control_plane.exceptions import (
    ControlledProposalValidator,
    ExceptionCaseFactory,
    FallbackProposal,
    ProposalDecision,
)
from droidrun.control_plane.models import (
    ActionResultReport,
    AspectBucket,
    ExceptionStatus,
    ModelArtifact,
    ModelBundle,
    ModelBundleEntry,
    ModelCompatibility,
    ReleaseStatus,
    WorkflowDefinition,
    WorkflowRelease,
    format_timestamp,
    parse_semver,
    require_identifier,
    require_text,
    semver_key,
    utc_now,
)
from droidrun.control_plane.publisher import StaticHttpsPackagePublisher
from droidrun.control_plane.results import aggregate_metrics, latest_reports
from droidrun.control_plane.signing import (
    SigningKey,
    canonical_json,
    model_bundle_payload,
    release_payload,
    verify_release_document,
)
from droidrun.control_plane.store import ConflictError, ControlPlaneStore
from droidrun.control_plane.workflow_packages import (
    sign_portal_workflow_package,
    verify_portal_workflow_package,
)

logger = logging.getLogger("droidrun")
_SUPPORTED_RUNTIMES = frozenset({"litert", "onnxruntime", "ncnn"})


class UnknownReleaseError(ValueError):
    pass


class SyncUnavailableError(RuntimeError):
    """The public model state cannot currently be queried safely."""


def _validated_model_artifact(payload: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise ValueError("model artifact must be an object")
    artifact = dict(payload)
    for field in (
        "app_id",
        "aspect_bucket",
        "model_id",
        "version",
        "runtime",
        "uri",
        "sha256",
        "size_bytes",
        "input_width",
        "input_height",
        "package_format",
        "compatibility",
    ):
        if field not in artifact:
            raise ValueError(f"model artifact is missing {field}")
    require_identifier(artifact["app_id"], "app_id")
    require_identifier(artifact["aspect_bucket"], "aspect_bucket")
    require_identifier(artifact["model_id"], "model_id")
    parse_semver(artifact["version"])
    compatibility_raw = artifact["compatibility"]
    if not isinstance(compatibility_raw, Mapping):
        raise ValueError("compatibility must be an object")
    compatibility = ModelCompatibility.from_dict(compatibility_raw)
    # Reuse the bundle-entry validator so manually registered artifacts and
    # auto-imported artifacts obey exactly the same rules.
    entry = ModelBundleEntry(
        app_id=artifact["app_id"],
        model_id=artifact["model_id"],
        version=artifact["version"],
        runtime=artifact["runtime"],
        uri=artifact["uri"],
        sha256=artifact["sha256"],
        size_bytes=artifact["size_bytes"],
        input_width=artifact["input_width"],
        input_height=artifact["input_height"],
        package_format=artifact["package_format"],
        compatibility=compatibility,
    )
    return {
        "app_id": entry.app_id,
        "aspect_bucket": artifact["aspect_bucket"],
        "model_id": entry.model_id,
        "version": entry.version,
        "runtime": entry.runtime,
        "uri": entry.uri,
        "sha256": entry.sha256,
        "size_bytes": entry.size_bytes,
        "input_width": entry.input_width,
        "input_height": entry.input_height,
        "compatibility": compatibility.to_dict(),
        "package_format": entry.package_format,
    }


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _ppm(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{name} must be a number")
    try:
        decimal_value = Decimal(str(value)) * Decimal("1000000")
    except Exception as error:
        raise ValueError(f"{name} is not a valid number") from error
    if decimal_value != decimal_value.to_integral_value():
        raise ValueError(f"{name} cannot be represented exactly in integer PPM")
    return int(decimal_value)


def _safe_archive_path(name: str) -> str:
    if not name or "\\" in name or "\x00" in name:
        raise ValueError("package contains an invalid file name")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("package contains an unsafe file path")
    return str(path)


@dataclass(frozen=True)
class IngestSummary:
    received: int
    inserted: int
    duplicates: int
    exceptions_created: int


class ControlPlaneService:
    def __init__(
        self,
        store: ControlPlaneStore,
        signing_key: SigningKey,
        publisher: StaticHttpsPackagePublisher,
        proposal_validator: ControlledProposalValidator | None = None,
        training_artifacts_root: str | Path | None = None,
    ) -> None:
        self.store = store
        self.signing_key = signing_key
        self.publisher = publisher
        self.training_artifacts_root = (
            Path(training_artifacts_root).expanduser().resolve()
            if training_artifacts_root is not None
            else None
        )
        self.proposal_validator = proposal_validator or ControlledProposalValidator()

    def register_workflow(
        self,
        workflow: WorkflowDefinition | Mapping[str, Any],
        actor: str = "operator",
    ) -> WorkflowDefinition:
        definition = (
            workflow
            if isinstance(workflow, WorkflowDefinition)
            else WorkflowDefinition.from_dict(workflow)
        )
        created = self.store.save_workflow(definition.to_dict())
        if created:
            self.store.append_audit(
                "workflow.registered",
                actor,
                "workflow",
                f"{definition.workflow_id}@{definition.version}",
                {"app_id": definition.app_id, "app_versions": list(definition.app_versions)},
            )
        return definition

    def register_model(
        self,
        model: ModelArtifact | Mapping[str, Any],
        actor: str = "operator",
    ) -> ModelArtifact:
        if isinstance(model, ModelArtifact):
            artifact = model
        else:
            payload = dict(model)
            if not payload.get("uri"):
                payload["uri"] = self.publisher.model_url_for(
                    str(payload["model_id"]),
                    str(payload["version"]),
                )
            artifact = ModelArtifact.from_dict(payload)
        created = self.store.save_release_model(artifact.to_dict())
        if created:
            self.store.append_audit(
                "model.registered",
                actor,
                "model",
                f"{artifact.model_id}@{artifact.version}",
                {"sha256": artifact.sha256, "runtime": artifact.runtime},
            )
        return artifact

    def register_model_artifact(
        self,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        artifact = _validated_model_artifact(payload)
        self.store.save_model_artifact(artifact)
        return artifact

    def rebuild_model_bundle(
        self,
        bucket: AspectBucket,
    ) -> dict[str, Any] | None:
        artifacts = self.store.list_model_artifacts(bucket.bucket_id)
        latest_by_app: dict[str, dict[str, Any]] = {}
        for artifact in artifacts:
            current = latest_by_app.get(artifact["app_id"])
            if current is None or semver_key(artifact["version"]) > semver_key(current["version"]):
                latest_by_app[artifact["app_id"]] = artifact
        entries: list[ModelBundleEntry] = []
        for app_id in sorted(latest_by_app):
            artifact = latest_by_app[app_id]
            compatibility = ModelCompatibility(
                tuple(artifact["compatibility"]["platforms"]),
                artifact["compatibility"]["aspect_ratio_min_ppm"],
                artifact["compatibility"]["aspect_ratio_max_ppm"],
            )
            entry = ModelBundleEntry(
                app_id=app_id,
                model_id=str(artifact["model_id"]),
                version=str(artifact["version"]),
                runtime=str(artifact["runtime"]),
                uri=str(artifact["uri"]),
                sha256=str(artifact["sha256"]),
                size_bytes=int(artifact["size_bytes"]),
                input_width=int(artifact["input_width"]),
                input_height=int(artifact["input_height"]),
                package_format="vision-zip-v1",
                compatibility=compatibility,
            )
            if (
                entry.input_width != bucket.input_width
                or entry.input_height != bucket.input_height
                or entry.compatibility.aspect_ratio_min_ppm != bucket.aspect_ratio_min_ppm
                or entry.compatibility.aspect_ratio_max_ppm != bucket.aspect_ratio_max_ppm
            ):
                raise ValueError(
                    f"artifact {entry.app_id}@{entry.version} does not match "
                    f"aspect bucket {bucket.bucket_id}"
                )
            entries.append(entry)
        if not entries:
            return None

        candidate_entries = [entry.to_dict() for entry in entries]
        material = {
            "aspect_bucket": bucket.to_dict(),
            "models": candidate_entries,
        }
        digest = hashlib.sha256(canonical_json(material)).hexdigest()
        current = self.store.get_current_model_bundle(bucket.bucket_id)
        if current is not None:
            if (
                current.get("models", []) == candidate_entries
                and current.get("aspect_bucket") == bucket.to_dict()
            ):
                return current

        # Deterministic, content-addressed identity keeps repeated scans idempotent.
        bundle_id = f"mb-{digest[:32]}"
        bundle = ModelBundle(
            schema_version=1,
            bundle_type="model_bundle",
            bundle_id=bundle_id,
            aspect_bucket=bucket,
            created_at=utc_now(),
            models=tuple(entries),
        )
        unsigned = bundle.payload()
        signature, digest = self.signing_key.sign(model_bundle_payload(unsigned))
        document = {
            **unsigned,
            "key_id": self.signing_key.key_id,
            "payload_sha256": digest,
            "signature": signature,
        }
        url = self.publisher.publish_model_bundle(bundle_id, document)
        document["package_url"] = url
        self.store.save_model_bundle(document)
        self.store.set_current_model_bundle(bucket.bucket_id, bundle_id)
        return document

    def sync_model_bundles(
        self,
        width: int,
        height: int,
        installed_models: Iterable[Mapping[str, Any]],
    ) -> dict[str, Any]:
        if width <= 0 or height <= 0:
            return {"bundles": []}
        installed: set[tuple[str, str, str]] = set()
        for item in installed_models:
            if not isinstance(item, Mapping):
                raise ValueError("installed model entries must be objects")
            installed.add(
                (
                    str(item.get("appId") or ""),
                    str(item.get("modelId") or ""),
                    str(item.get("version") or ""),
                )
            )
        try:
            current_bundles = self.store.list_current_model_bundles()
        except sqlite3.Error as error:
            raise SyncUnavailableError("current model bundles are unavailable") from error
        matches: list[dict[str, Any]] = []
        for document in current_bundles:
            bucket_payload = document["aspect_bucket"]
            bucket = AspectBucket(
                bucket_id=bucket_payload["id"],
                input_width=int(bucket_payload["input_width"]),
                input_height=int(bucket_payload["input_height"]),
                aspect_ratio_min_ppm=int(bucket_payload["aspect_ratio_min_ppm"]),
                aspect_ratio_max_ppm=int(bucket_payload["aspect_ratio_max_ppm"]),
            )
            if bucket.matches(width, height):
                matches.append(document)
        if len(matches) > 1:
            raise SyncUnavailableError("resolution matches more than one aspect bucket")
        if not matches:
            return {"bundles": []}
        document = matches[0]
        missing = any(
            (entry["app_id"], entry["model_id"], entry["version"]) not in installed
            for entry in document["models"]
        )
        if not missing:
            return {"bundles": []}
        return {
            "bundles": [
                {
                    "bundleId": document["bundle_id"],
                    "url": document["package_url"],
                }
            ]
        }

    def import_training_artifacts(
        self, training_artifacts_root: str | Path
    ) -> list[dict[str, Any]]:
        root = Path(training_artifacts_root).expanduser().resolve()
        if not root.is_dir():
            return []

        imported: list[dict[str, Any]] = []
        for report_path in sorted(root.rglob("report.json")):
            try:
                artifact, aspect_bucket, zip_path = self._load_training_artifact(
                    root, report_path.parent
                )
                model_id = artifact["model_id"]
                version = artifact["version"]
                app_id = artifact["app_id"]

                model_uri = self.publisher.publish_model_zip(model_id, version, zip_path)
                artifact["uri"] = model_uri
                artifact = _validated_model_artifact(artifact)
                self.store.save_model_artifact(artifact)
                bundle = self.rebuild_model_bundle(aspect_bucket)
                imported.append(
                    {
                        "app_id": app_id,
                        "model_id": model_id,
                        "version": version,
                        "bundle_id": bundle["bundle_id"] if bundle is not None else None,
                    }
                )
            except (
                OSError,
                json.JSONDecodeError,
                KeyError,
                TypeError,
                ValueError,
                zipfile.BadZipFile,
                ConflictError,
            ) as error:
                logger.warning(
                    "Skipping invalid training artifact %s: %s",
                    report_path.parent,
                    error,
                )
                continue
        return imported

    def _load_training_artifact(
        self,
        root: Path,
        artifact_dir: Path,
    ) -> tuple[dict[str, Any], AspectBucket, Path]:
        resolved_dir = artifact_dir.resolve()
        if resolved_dir != root and root not in resolved_dir.parents:
            raise ValueError("artifact directory escapes training_artifacts_root")
        report_path = resolved_dir / "report.json"
        manifest_path = resolved_dir / "manifest.json"
        zip_path = resolved_dir / "model-package.zip"
        if not manifest_path.is_file() or not zip_path.is_file():
            raise ValueError("artifact is missing manifest.json or model-package.zip")

        report = json.loads(report_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(report, dict) or not isinstance(manifest, dict):
            raise ValueError("report and manifest must be JSON objects")
        if report.get("success") is False or str(report.get("status", "")).lower() in {
            "failed",
            "failure",
            "error",
        }:
            raise ValueError("training report does not describe a successful run")

        model_id = require_identifier(manifest.get("modelId"), "modelId")
        version = require_identifier(manifest.get("version"), "version")
        parse_semver(version)
        runtime = manifest.get("engine")
        if runtime not in _SUPPORTED_RUNTIMES:
            raise ValueError("manifest engine is not a supported runtime")
        report_app = report.get("app")
        report_app_id = (
            report_app.get("id") if isinstance(report_app, Mapping) else None
        ) or report.get("app_id")
        app_obj = manifest.get("app")
        app_id_raw = app_obj.get("id") if isinstance(app_obj, Mapping) else None
        if app_id_raw is None:
            metadata = manifest.get("metadata")
            app_id_raw = metadata.get("appId") if isinstance(metadata, Mapping) else None
        if app_id_raw is None:
            # Legacy training packages only carried the App identity in report.json.
            app_id_raw = report_app_id
        app_id = require_identifier(app_id_raw, "appId")

        input_raw = manifest.get("input")
        if not isinstance(input_raw, Mapping):
            raise ValueError("manifest input is missing")
        input_width = _positive_int(input_raw.get("width"), "input.width")
        input_height = _positive_int(input_raw.get("height"), "input.height")
        bucket_raw = manifest.get("aspectBucket")
        if not isinstance(bucket_raw, Mapping):
            raise ValueError("manifest aspectBucket is missing")
        bucket_id = require_identifier(bucket_raw.get("id"), "aspectBucket.id")
        bucket_width = _positive_int(bucket_raw.get("width"), "aspectBucket.width")
        bucket_height = _positive_int(bucket_raw.get("height"), "aspectBucket.height")
        if bucket_width != input_width or bucket_height != input_height:
            raise ValueError("aspect bucket dimensions disagree with model input")
        min_ppm = _ppm(bucket_raw.get("aspectMin"), "aspectBucket.aspectMin")
        max_ppm = _ppm(bucket_raw.get("aspectMax"), "aspectBucket.aspectMax")
        aspect_bucket = AspectBucket(
            bucket_id=bucket_id,
            input_width=bucket_width,
            input_height=bucket_height,
            aspect_ratio_min_ppm=min_ppm,
            aspect_ratio_max_ppm=max_ppm,
        )

        export = report.get("export")
        if not isinstance(export, Mapping):
            raise ValueError("training report has no export section")
        export_format = export.get("format")
        if not isinstance(export_format, str) or not export_format.strip():
            raise ValueError("training report export format is missing")
        report_model_id = report.get("model_id")
        report_version = report.get("model_version", report.get("version"))
        if report_model_id != model_id or report_version != version or report_app_id != app_id:
            raise ValueError("training report identity disagrees with manifest")
        report_runtime = report.get("runtime") or export.get("runtime")
        if report_runtime is not None and report_runtime != runtime:
            raise ValueError("training report runtime disagrees with manifest")
        training = report.get("training")
        if isinstance(training, Mapping):
            report_width = training.get("inputs", training.get("width"))
            report_height = training.get("height")
            if (
                report_width is not None
                and _positive_int(report_width, "training.inputs") != input_width
            ):
                raise ValueError("training report input width disagrees with manifest")
            if (
                report_height is not None
                and _positive_int(report_height, "training.height") != input_height
            ):
                raise ValueError("training report input height disagrees with manifest")
            report_bucket_id = training.get("aspectBucketId", training.get("bucket_id"))
            if report_bucket_id is not None and report_bucket_id != bucket_id:
                raise ValueError("training report aspect bucket disagrees with manifest")

        zip_bytes = zip_path.read_bytes()
        zip_sha256 = hashlib.sha256(zip_bytes).hexdigest()
        report_package_sha256 = export.get("package_sha256")
        if not isinstance(report_package_sha256, str) or report_package_sha256 != zip_sha256:
            raise ValueError("training report package_sha256 does not match model-package.zip")

        declared = manifest.get("files")
        if not isinstance(declared, Mapping) or not declared:
            raise ValueError("manifest files section is missing")
        with zipfile.ZipFile(zip_path, "r") as archive:
            infos = archive.infolist()
            file_names = [info.filename for info in infos if not info.is_dir()]
            if len(file_names) != len(set(file_names)):
                raise ValueError("package contains duplicate file entries")
            names = set(file_names)
            if "manifest.json" not in names:
                raise ValueError("package is missing manifest.json")
            for name in names:
                _safe_archive_path(name)
            zipped_manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            if zipped_manifest != manifest:
                raise ValueError("package manifest.json differs from outer manifest.json")
            extra = names - {"manifest.json"} - {str(name) for name in declared}
            if extra:
                raise ValueError("package contains files not declared by the manifest")
            for raw_name, specification in declared.items():
                name = _safe_archive_path(str(raw_name))
                if not isinstance(specification, Mapping):
                    raise ValueError("manifest file specification must be an object")
                expected_sha = specification.get("sha256")
                if not isinstance(expected_sha, str) or len(expected_sha) != 64:
                    raise ValueError("manifest file sha256 is invalid")
                if name not in names:
                    raise ValueError("manifest declares a file missing from the package")
                actual_sha = hashlib.sha256(archive.read(name)).hexdigest()
                if actual_sha != expected_sha:
                    raise ValueError("package file digest disagrees with manifest")

        artifact = {
            "app_id": app_id,
            "aspect_bucket": bucket_id,
            "model_id": model_id,
            "version": version,
            "runtime": runtime,
            "uri": "https://placeholder.invalid/model-package.zip",
            "sha256": zip_sha256,
            "size_bytes": len(zip_bytes),
            "input_width": input_width,
            "input_height": input_height,
            "compatibility": {
                "platforms": ["android"],
                "aspect_ratio_min_ppm": min_ppm,
                "aspect_ratio_max_ppm": max_ppm,
            },
            "package_format": "vision-zip-v1",
        }
        return artifact, aspect_bucket, zip_path

    def publish_bundle(
        self,
        workflow_id: str,
        workflow_version: str,
        model_refs: Iterable[tuple[str, str]],
        *,
        channel: str = "stable",
        rollout_percent: int = 100,
        actor: str = "operator",
        bundle_id: str | None = None,
    ) -> WorkflowRelease:
        require_identifier(channel, "channel")
        if not 0 <= rollout_percent <= 100:
            raise ValueError("rollout_percent must be between 0 and 100")
        workflow_raw = self.store.get_workflow(workflow_id, workflow_version)
        if workflow_raw is None:
            raise ValueError(f"workflow {workflow_id}@{workflow_version} is not registered")
        workflow = WorkflowDefinition.from_dict(workflow_raw)

        models: list[ModelArtifact] = []
        for model_id, model_version in model_refs:
            model_raw = self.store.get_release_model(model_id, model_version)
            if model_raw is None:
                raise ValueError(f"model {model_id}@{model_version} is not registered")
            model = ModelArtifact.from_dict(model_raw)
            if model.app_id != workflow.app_id:
                raise ValueError(
                    f"model {model.model_id} targets {model.app_id}, not {workflow.app_id}"
                )
            if not set(model.app_versions).intersection(workflow.app_versions):
                raise ValueError(f"model {model.model_id} has no compatible app version")
            models.append(model)
        if not models:
            raise ValueError("a release bundle must include at least one model")
        if len({(model.model_id, model.version) for model in models}) != len(models):
            raise ValueError("a release bundle must not contain duplicate model versions")

        release_id = bundle_id or (f"{workflow.workflow_id}-{workflow.version}-{uuid4().hex[:8]}")
        require_identifier(release_id, "bundle_id")
        if self.store.get_release(release_id) is not None:
            raise ValueError(f"release {release_id} already exists and is immutable")
        created_at = utc_now()
        unsigned = {
            "bundle_id": release_id,
            "workflow": workflow.to_dict(),
            "models": [model.to_dict() for model in models],
            "channel": channel,
            "rollout_percent": rollout_percent,
            "created_at": format_timestamp(created_at),
        }
        signature, digest = self.signing_key.sign(release_payload(unsigned))
        release = WorkflowRelease(
            bundle_id=release_id,
            workflow=workflow,
            models=tuple(models),
            channel=channel,
            rollout_percent=rollout_percent,
            key_id=self.signing_key.key_id,
            signature=signature,
            payload_sha256=digest,
            package_url=self.publisher.url_for(release_id),
            status=ReleaseStatus.PUBLISHED,
            created_at=created_at,
            published_at=utc_now(),
        )
        document = release.to_dict()
        if not verify_release_document(document, self.signing_key):
            raise RuntimeError("newly signed release failed verification")
        self.publisher.publish(release_id, document)
        self.store.save_release(document)
        self.store.append_audit(
            "release.published",
            actor,
            "release",
            release_id,
            {
                "workflow": f"{workflow.workflow_id}@{workflow.version}",
                "models": [f"{model.model_id}@{model.version}" for model in models],
                "channel": channel,
                "rollout_percent": rollout_percent,
                "sha256": digest,
            },
        )
        return release

    def verify_release(self, bundle_id: str) -> bool:
        document = self.store.get_release(bundle_id)
        if document is None:
            return False
        return verify_release_document(document, self.signing_key)

    def publish_portal_workflow_package(
        self,
        unsigned_payload: Mapping[str, Any],
        *,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Sign and publish a Portal workflow package; never invoke a Portal run."""
        document = sign_portal_workflow_package(unsigned_payload, self.signing_key)
        bundle_id = document["bundle_id"]
        existing = self.store.get_portal_workflow_package(bundle_id)
        if existing is not None and existing != document:
            raise ValueError(f"portal workflow package {bundle_id} already exists and is immutable")
        package_url = self.publisher.publish_workflow_package(bundle_id, document)
        self.store.save_portal_workflow_package(document)
        self.store.append_audit(
            "portal_workflow_package.published",
            actor,
            "portal_workflow_package",
            bundle_id,
            {
                "workflow": (
                    f"{document['workflow']['workflow_id']}@{document['workflow']['version']}"
                ),
                "channel": document["channel"],
                "rollout_percent": document["rollout_percent"],
                "sha256": document["payload_sha256"],
                "package_url": package_url,
            },
        )
        return {
            "document": document,
            "package_url": package_url,
        }

    def verify_portal_workflow_package(self, bundle_id: str) -> bool:
        document = self.store.get_portal_workflow_package(bundle_id)
        if document is None:
            return False
        return verify_portal_workflow_package(document, self.signing_key)

    def select_portal_workflow_package(
        self,
        bundle_id: str,
        *,
        actor: str = "operator",
    ) -> dict[str, Any]:
        """Select one published workflow package for future Portal synchronization."""
        document = self.store.get_portal_workflow_package(bundle_id)
        if document is None:
            raise ValueError(f"portal workflow package {bundle_id} does not exist")
        if not verify_portal_workflow_package(document, self.signing_key):
            raise ValueError(f"portal workflow package {bundle_id} failed verification")
        selected = self.store.select_portal_workflow_package(bundle_id)
        if selected is None:
            raise ValueError(f"portal workflow package {bundle_id} does not exist")
        workflow = selected["workflow"]
        self.store.append_audit(
            "portal_workflow_package.selected",
            actor,
            "portal_workflow_package",
            bundle_id,
            {
                "workflow": f"{workflow['workflow_id']}@{workflow['version']}",
                "name": workflow["name"],
            },
        )
        return selected

    def sync_portal_workflows(
        self,
        installed_workflows: Iterable[Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Return the complete desired workflow set for Portal-local reconciliation."""
        for item in installed_workflows:
            if not isinstance(item, Mapping):
                raise ValueError("installed workflow entries must be objects")
            identity = tuple(
                str(item.get(field) or "").strip()
                for field in ("bundleId", "workflowId", "version")
            )
            if any(not value for value in identity):
                raise ValueError("installed workflow identity is incomplete")
        try:
            current = self.store.list_current_portal_workflow_packages()
        except sqlite3.Error as error:
            raise SyncUnavailableError("current workflow packages are unavailable") from error
        workflows: list[dict[str, Any]] = []
        for document in current:
            if not verify_portal_workflow_package(document, self.signing_key):
                raise SyncUnavailableError("current workflow package failed verification")
            workflow = document["workflow"]
            bundle_id = document["bundle_id"]
            workflows.append(
                {
                    "bundleId": bundle_id,
                    "workflowId": workflow["workflow_id"],
                    "version": workflow["version"],
                    "name": workflow["name"],
                    "url": self.publisher.workflow_package_url_for(bundle_id),
                }
            )
        return {"workflows": workflows}

    def enroll_device_sync_token(
        self,
        device_id: str,
        *,
        actor: str = "operator",
    ) -> dict[str, str] | None:
        """Enroll one previously unknown device; an existing identity is never rotated here."""
        normalized = device_id.strip()
        if not normalized or len(normalized) > 256 or any(ord(ch) < 32 for ch in normalized):
            raise ValueError("device_id is invalid")
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if not self.store.enroll_device_sync_token(normalized, digest):
            return None
        self.store.append_audit(
            "device_sync_token.enrolled",
            actor,
            "device",
            normalized,
            {},
        )
        return {"device_id": normalized, "token": token}

    def authenticate_device_sync_token(self, device_id: str, token: str) -> bool:
        if not device_id or not token:
            return False
        try:
            expected = self.store.get_device_sync_token_digest(device_id)
        except sqlite3.Error:
            return False
        if expected is None:
            return False
        actual = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return hmac.compare_digest(actual, expected)

    def revoke_device_sync_token(
        self,
        device_id: str,
        *,
        actor: str = "operator",
    ) -> None:
        normalized = device_id.strip()
        if not normalized or not self.store.revoke_device_sync_token(normalized):
            raise ValueError(f"sync credential for device {device_id} does not exist")
        self.store.append_audit(
            "device_sync_token.revoked",
            actor,
            "device",
            normalized,
            {},
        )

    def change_release_status(
        self,
        bundle_id: str,
        status: ReleaseStatus,
        actor: str = "operator",
        reason: str = "",
    ) -> dict[str, Any]:
        current = self.store.get_release(bundle_id)
        if current is None:
            raise UnknownReleaseError(bundle_id)
        if status is ReleaseStatus.PUBLISHED:
            raise ValueError("use publish_bundle to create a published release")
        old_status = ReleaseStatus(current["status"])
        if old_status is ReleaseStatus.REVOKED:
            raise ValueError("a revoked release cannot change status")
        changed_at = utc_now()
        status_payload = {
            "bundle_id": bundle_id,
            "status": status.value,
            "updated_at": format_timestamp(changed_at),
            "reason": reason.strip(),
        }
        signature, digest = self.signing_key.sign(status_payload)
        status_document = {
            "schema_version": 1,
            **status_payload,
            "key_id": self.signing_key.key_id,
            "signature": signature,
            "payload_sha256": digest,
        }
        status_url = self.publisher.publish_status(bundle_id, status_document)
        updated = self.store.update_release_status(bundle_id, status.value)
        assert updated is not None
        self.store.append_audit(
            f"release.{status.value}",
            actor,
            "release",
            bundle_id,
            {
                "from": old_status.value,
                "reason": reason.strip(),
                "status_url": status_url,
                "sha256": digest,
                "document": status_document,
            },
        )
        return updated

    def ingest_reports(
        self,
        reports: Iterable[ActionResultReport | Mapping[str, Any]],
    ) -> IngestSummary:
        parsed: list[ActionResultReport] = []
        for value in reports:
            report = (
                value
                if isinstance(value, ActionResultReport)
                else ActionResultReport.from_dict(value)
            )
            release = self.store.get_release(report.bundle_id)
            if release is None:
                raise UnknownReleaseError(report.bundle_id)
            if release["status"] == ReleaseStatus.REVOKED.value:
                raise ValueError(f"release {report.bundle_id} is revoked")
            workflow = release["workflow"]
            if (
                report.workflow_id != workflow["workflow_id"]
                or report.workflow_version != workflow["version"]
            ):
                raise ValueError("report workflow does not match the referenced release")
            parsed.append(report)

        inserted = self.store.save_results([report.to_dict() for report in parsed])
        exceptions_created = 0
        for report in parsed:
            case = ExceptionCaseFactory.from_report(report)
            if case is not None and self.store.save_exception(case):
                exceptions_created += 1
                self.store.append_audit(
                    "exception.opened",
                    "system",
                    "exception",
                    case.case_id,
                    {"reason": case.reason, "event_id": case.event_id},
                )
        summary = IngestSummary(
            received=len(parsed),
            inserted=inserted,
            duplicates=len(parsed) - inserted,
            exceptions_created=exceptions_created,
        )
        self.store.append_audit(
            "results.ingested",
            "portal",
            "result_batch",
            f"batch-{uuid4().hex[:12]}",
            {
                "received": summary.received,
                "inserted": summary.inserted,
                "duplicates": summary.duplicates,
                "exceptions_created": summary.exceptions_created,
                "event_ids": [report.event_id for report in parsed],
            },
        )
        return summary

    def metrics(self) -> dict[str, Any]:
        return aggregate_metrics(self.store.list_results())

    def list_exceptions(self) -> list[dict[str, Any]]:
        return self.store.list_exceptions()

    def resolve_exception(
        self,
        case_id: str,
        *,
        status: ExceptionStatus,
        resolution: str,
        actor: str = "operator",
    ) -> dict[str, Any]:
        if status not in {ExceptionStatus.RESOLVED, ExceptionStatus.NEEDS_REVIEW}:
            raise ValueError("exception can only be resolved or sent to human review")
        resolution = require_text(resolution, "resolution")
        updated = self.store.resolve_exception(case_id, status, resolution)
        if updated is None:
            raise ValueError(f"unknown exception {case_id}")
        self.store.append_audit(
            "exception.updated",
            actor,
            "exception",
            case_id,
            {"status": status.value, "resolution": resolution},
        )
        return updated

    def validate_fallback_proposal(
        self,
        case_id: str,
        proposal: FallbackProposal,
        *,
        screen_width: int,
        screen_height: int,
    ) -> ProposalDecision:
        case = next(
            (item for item in self.store.list_exceptions() if item["case_id"] == case_id),
            None,
        )
        if case is None:
            raise ValueError(f"unknown exception {case_id}")
        release = self.store.get_release(case["bundle_id"])
        if release is None:
            raise UnknownReleaseError(case["bundle_id"])
        return self.proposal_validator.validate(
            case,
            proposal,
            release,
            screen_width,
            screen_height,
        )

    def dashboard_snapshot(self) -> dict[str, Any]:
        releases = self.store.list_releases()
        reports = self.store.list_results()
        return {
            "workflows": self.store.list_workflows(),
            "models": self.store.list_model_artifacts(),
            "releases": releases,
            "metrics": aggregate_metrics(reports),
            "recent_reports": latest_reports(reports, 100),
            "exceptions": self.store.list_exceptions(),
            "audit": self.store.list_audit(500),
            "signing_key_id": self.signing_key.key_id,
            "package_base_url": self.publisher.public_base_url,
            "database_path": str(self.store.path),
        }


def default_state_dir() -> Path:
    override = os.environ.get("DROIDRUN_CONTROL_STATE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    xdg_state = os.environ.get("XDG_STATE_HOME")
    if xdg_state:
        return (Path(xdg_state).expanduser() / "droidrun").resolve()
    return (Path.home() / ".local" / "state" / "droidrun").resolve()


def create_default_service() -> ControlPlaneService:
    state_dir = default_state_dir()
    config = load_control_plane_config(state_dir=state_dir)
    store = ControlPlaneStore(
        os.environ.get("DROIDRUN_CONTROL_DB", state_dir / "control-plane.sqlite3")
    )
    configured_key_path = config.signing_key_path or state_dir / "release-signing-key.json"
    signing_key = SigningKey.load_or_create(
        os.environ.get("DROIDRUN_SIGNING_KEY", configured_key_path)
    )
    publisher = StaticHttpsPackagePublisher(
        config.package_root,
        config.package_base_url,
    )
    return ControlPlaneService(
        store,
        signing_key,
        publisher,
        training_artifacts_root=config.training_artifacts_root,
    )
