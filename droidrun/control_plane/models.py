"""Domain models for the deterministic control-plane path."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Mapping
from urllib.parse import urlparse


_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SEMVER = re.compile(
    r"^(0|[1-9][0-9]{0,2})\."
    r"(0|[1-9][0-9]{0,3})\."
    r"(0|[1-9][0-9]{0,4})$"
)


def parse_semver(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or not _SEMVER.fullmatch(value):
        raise ValueError("version must be a semantic MAJOR.MINOR.PATCH string")
    major, minor, patch = (int(part) for part in value.split("."))
    if major > 100 or minor > 1000 or patch > 10000:
        raise ValueError("semantic version component is out of range")
    return major, minor, patch


def semver_key(value: str) -> tuple[int, int, int]:
    return parse_semver(value)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_timestamp(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


def format_timestamp(value: datetime) -> str:
    return parse_timestamp(value).isoformat().replace("+00:00", "Z")


def require_identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{name} must be a safe identifier")
    return value


def require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


class ReleaseStatus(str, Enum):
    PUBLISHED = "published"
    DEPRECATED = "deprecated"
    REVOKED = "revoked"


class RiskLevel(str, Enum):
    LOW = "low"
    HIGH = "high"


class ReportStatus(str, Enum):
    SUCCESS = "success"
    NO_OP = "no_op"
    LOADING = "loading"
    UNEXPECTED_DIALOG = "unexpected_dialog"
    WRONG_PAGE = "wrong_page"
    AMBIGUOUS = "ambiguous"
    FAILED = "failed"
    UNKNOWN_PAGE = "unknown_page"
    RECOGNITION_FAILURE = "recognition_failure"

    @property
    def is_terminal(self) -> bool:
        return self is not ReportStatus.LOADING


class ExceptionStatus(str, Enum):
    OPEN = "open"
    ANALYZING = "analyzing"
    NEEDS_REVIEW = "needs_review"
    RESOLVED = "resolved"


@dataclass(frozen=True)
class TargetDefinition:
    target_id: str
    page_state: str
    risk: RiskLevel = RiskLevel.LOW

    def __post_init__(self) -> None:
        require_identifier(self.target_id, "target_id")
        require_identifier(self.page_state, "page_state")

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "page_state": self.page_state,
            "risk": self.risk.value,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "TargetDefinition":
        return cls(
            target_id=value["target_id"],
            page_state=value["page_state"],
            risk=RiskLevel(value.get("risk", RiskLevel.LOW.value)),
        )


@dataclass(frozen=True)
class WorkflowDefinition:
    workflow_id: str
    version: str
    name: str
    app_id: str
    app_versions: tuple[str, ...]
    entry_state: str
    states: tuple[str, ...]
    targets: tuple[TargetDefinition, ...]
    allowed_actions: frozenset[str]
    max_steps: int = 200
    timeout_seconds: int = 600

    def __post_init__(self) -> None:
        require_identifier(self.workflow_id, "workflow_id")
        require_identifier(self.version, "workflow version")
        require_text(self.name, "workflow name")
        require_identifier(self.app_id, "app_id")
        require_identifier(self.entry_state, "entry_state")
        if not self.app_versions or any(not item.strip() for item in self.app_versions):
            raise ValueError("app_versions must not be empty")
        if len(set(self.states)) != len(self.states) or not self.states:
            raise ValueError("states must be unique and non-empty")
        if self.entry_state not in self.states:
            raise ValueError("entry_state must be one of states")
        target_ids = [target.target_id for target in self.targets]
        if not target_ids or len(set(target_ids)) != len(target_ids):
            raise ValueError("targets must be unique and non-empty")
        if any(target.page_state not in self.states for target in self.targets):
            raise ValueError("every target page_state must be declared in states")
        if not self.allowed_actions:
            raise ValueError("allowed_actions must not be empty")
        for action in self.allowed_actions:
            require_identifier(action, "allowed action")
        if self.max_steps < 1 or self.max_steps > 10_000:
            raise ValueError("max_steps must be between 1 and 10000")
        if self.timeout_seconds < 1:
            raise ValueError("timeout_seconds must be positive")

    def to_dict(self) -> dict[str, Any]:
        return {
            "workflow_id": self.workflow_id,
            "version": self.version,
            "name": self.name,
            "app_id": self.app_id,
            "app_versions": list(self.app_versions),
            "entry_state": self.entry_state,
            "states": list(self.states),
            "targets": [target.to_dict() for target in self.targets],
            "allowed_actions": sorted(self.allowed_actions),
            "max_steps": self.max_steps,
            "timeout_seconds": self.timeout_seconds,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "WorkflowDefinition":
        return cls(
            workflow_id=value["workflow_id"],
            version=value["version"],
            name=value["name"],
            app_id=value["app_id"],
            app_versions=tuple(value["app_versions"]),
            entry_state=value["entry_state"],
            states=tuple(value["states"]),
            targets=tuple(TargetDefinition.from_dict(item) for item in value["targets"]),
            allowed_actions=frozenset(value["allowed_actions"]),
            max_steps=value.get("max_steps", 200),
            timeout_seconds=value.get("timeout_seconds", 600),
        )


@dataclass(frozen=True)
class ModelCompatibility:
    platforms: tuple[str, ...]
    aspect_ratio_min_ppm: int
    aspect_ratio_max_ppm: int

    def __post_init__(self) -> None:
        if not isinstance(self.platforms, tuple):
            raise ValueError("compatibility platforms must be a tuple")
        if not self.platforms or any(
            not isinstance(platform, str) or not platform.strip() for platform in self.platforms
        ):
            raise ValueError("compatibility platforms must be non-empty")
        if len(set(self.platforms)) != len(self.platforms):
            raise ValueError("compatibility platforms must be unique")
        if any(platform != "android" for platform in self.platforms):
            raise ValueError("compatibility platforms may only contain android")
        if (
            not isinstance(self.aspect_ratio_min_ppm, int)
            or isinstance(self.aspect_ratio_min_ppm, bool)
            or not isinstance(self.aspect_ratio_max_ppm, int)
            or isinstance(self.aspect_ratio_max_ppm, bool)
        ):
            raise ValueError("aspect ratio bounds must be integers")
        if not 0 < self.aspect_ratio_min_ppm < self.aspect_ratio_max_ppm <= 1_000_000:
            raise ValueError("aspect ratio bounds must satisfy 0 < min < max <= 1000000")

    def to_dict(self) -> dict[str, Any]:
        return {
            "platforms": list(self.platforms),
            "aspect_ratio_min_ppm": self.aspect_ratio_min_ppm,
            "aspect_ratio_max_ppm": self.aspect_ratio_max_ppm,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "ModelCompatibility":
        if not isinstance(value, Mapping):
            raise ValueError("compatibility must be an object")
        platforms = value["platforms"]
        if not isinstance(platforms, (list, tuple)):
            raise ValueError("compatibility platforms must be a list")
        return cls(
            platforms=tuple(platforms),
            aspect_ratio_min_ppm=value["aspect_ratio_min_ppm"],
            aspect_ratio_max_ppm=value["aspect_ratio_max_ppm"],
        )


@dataclass(frozen=True)
class AspectBucket:
    bucket_id: str
    input_width: int
    input_height: int
    aspect_ratio_min_ppm: int
    aspect_ratio_max_ppm: int

    def __post_init__(self) -> None:
        require_identifier(self.bucket_id, "aspect bucket id")
        if not (1 <= self.input_width <= 16_384 and 1 <= self.input_height <= 16_384):
            raise ValueError("aspect bucket input dimensions are invalid")
        if not 0 < self.aspect_ratio_min_ppm < self.aspect_ratio_max_ppm <= 1_000_000:
            raise ValueError("aspect ratio bounds must satisfy 0 < min < max <= 1000000")

    def matches(self, width: int, height: int) -> bool:
        if width <= 0 or height <= 0:
            return False
        return (
            width * 1_000_000 >= height * self.aspect_ratio_min_ppm
            and width * 1_000_000 < height * self.aspect_ratio_max_ppm
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.bucket_id,
            "input_width": self.input_width,
            "input_height": self.input_height,
            "aspect_ratio_min_ppm": self.aspect_ratio_min_ppm,
            "aspect_ratio_max_ppm": self.aspect_ratio_max_ppm,
        }


@dataclass(frozen=True)
class ModelBundleEntry:
    app_id: str
    model_id: str
    version: str
    runtime: str
    uri: str
    sha256: str
    size_bytes: int
    input_width: int
    input_height: int
    package_format: str
    compatibility: ModelCompatibility

    def __post_init__(self) -> None:
        require_identifier(self.app_id, "app_id")
        require_identifier(self.model_id, "model_id")
        parse_semver(self.version)
        if self.runtime not in {"litert", "onnxruntime", "ncnn"}:
            raise ValueError("unsupported model runtime")
        parsed_uri = urlparse(self.uri)
        if parsed_uri.scheme not in {"http", "https"} or not parsed_uri.netloc:
            raise ValueError("model uri must use http:// or https://")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("sha256 must contain 64 lowercase hexadecimal characters")
        if not isinstance(self.size_bytes, int) or isinstance(self.size_bytes, bool) or self.size_bytes <= 0:
            raise ValueError("size_bytes must be a positive integer")
        if not (1 <= self.input_width <= 16_384 and 1 <= self.input_height <= 16_384):
            raise ValueError("model input dimensions are invalid")
        if self.package_format != "vision-zip-v1":
            raise ValueError("package_format must be vision-zip-v1")
        if not isinstance(self.compatibility, ModelCompatibility):
            raise ValueError("compatibility must be ModelCompatibility")

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_id": self.app_id,
            "model_id": self.model_id,
            "version": self.version,
            "runtime": self.runtime,
            "uri": self.uri,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "input_width": self.input_width,
            "input_height": self.input_height,
            "package_format": self.package_format,
            "compatibility": self.compatibility.to_dict(),
        }


@dataclass(frozen=True)
class ModelBundle:
    schema_version: int
    bundle_type: str
    bundle_id: str
    aspect_bucket: AspectBucket
    created_at: datetime
    models: tuple[ModelBundleEntry, ...]

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("unsupported model bundle schema_version")
        if self.bundle_type != "model_bundle":
            raise ValueError("bundle_type must be model_bundle")
        require_identifier(self.bundle_id, "bundle_id")
        if not isinstance(self.aspect_bucket, AspectBucket):
            raise ValueError("aspect_bucket must be AspectBucket")
        if not self.models:
            raise ValueError("model bundle must contain at least one model")
        app_ids = [entry.app_id for entry in self.models]
        if len(set(app_ids)) != len(app_ids):
            raise ValueError("model bundle must contain each app at most once")
        if tuple(app_ids) != tuple(sorted(app_ids)):
            raise ValueError("model bundle entries must be sorted by app_id")
        for entry in self.models:
            if (
                entry.input_width != self.aspect_bucket.input_width
                or entry.input_height != self.aspect_bucket.input_height
                or entry.compatibility.aspect_ratio_min_ppm
                != self.aspect_bucket.aspect_ratio_min_ppm
                or entry.compatibility.aspect_ratio_max_ppm
                != self.aspect_bucket.aspect_ratio_max_ppm
            ):
                raise ValueError(
                    "model bundle entries must match the aspect bucket dimensions and range"
                )

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "bundle_type": self.bundle_type,
            "bundle_id": self.bundle_id,
            "aspect_bucket": self.aspect_bucket.to_dict(),
            "created_at": format_timestamp(self.created_at),
            "models": [entry.to_dict() for entry in self.models],
        }


@dataclass(frozen=True)
class ModelArtifact:
    model_id: str
    version: str
    app_id: str
    app_versions: tuple[str, ...]
    runtime: str
    uri: str
    sha256: str
    size_bytes: int
    input_width: int
    input_height: int
    labels: tuple[str, ...] = field(default_factory=tuple)
    package_format: str | None = None
    compatibility: ModelCompatibility | None = None

    def __post_init__(self) -> None:
        require_identifier(self.model_id, "model_id")
        require_identifier(self.version, "model version")
        require_identifier(self.app_id, "app_id")
        if not self.app_versions or any(not item.strip() for item in self.app_versions):
            raise ValueError("app_versions must not be empty")
        if self.runtime not in {"litert", "onnxruntime", "ncnn"}:
            raise ValueError("runtime must be litert, onnxruntime or ncnn")
        parsed_uri = urlparse(self.uri)
        if parsed_uri.scheme not in {"http", "https"} or not parsed_uri.netloc:
            raise ValueError("model uri must use http:// or https://")
        if not _SHA256.fullmatch(self.sha256):
            raise ValueError("sha256 must contain 64 lowercase hexadecimal characters")
        if self.size_bytes < 1:
            raise ValueError("size_bytes must be positive")
        if not (1 <= self.input_width <= 16_384 and 1 <= self.input_height <= 16_384):
            raise ValueError("model input dimensions are invalid")
        if len(set(self.labels)) != len(self.labels):
            raise ValueError("model labels must be unique")
        for label in self.labels:
            require_identifier(label, "model label")
        if self.package_format is not None and self.package_format != "vision-zip-v1":
            raise ValueError("package_format must be vision-zip-v1")
        if self.compatibility is not None and not isinstance(
            self.compatibility, ModelCompatibility
        ):
            raise ValueError("compatibility must be a ModelCompatibility")

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "model_id": self.model_id,
            "version": self.version,
            "app_id": self.app_id,
            "app_versions": list(self.app_versions),
            "runtime": self.runtime,
            "uri": self.uri,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "input_width": self.input_width,
            "input_height": self.input_height,
            "labels": list(self.labels),
        }
        if self.package_format is not None:
            payload["package_format"] = self.package_format
        if self.compatibility is not None:
            payload["compatibility"] = self.compatibility.to_dict()
        return payload

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "ModelArtifact":
        raw_compatibility = value.get("compatibility")
        return cls(
            model_id=value["model_id"],
            version=value["version"],
            app_id=value["app_id"],
            app_versions=tuple(value["app_versions"]),
            runtime=value["runtime"],
            uri=value["uri"],
            sha256=value["sha256"],
            size_bytes=value["size_bytes"],
            input_width=value["input_width"],
            input_height=value["input_height"],
            labels=tuple(value.get("labels", ())),
            package_format=value.get("package_format"),
            compatibility=(
                ModelCompatibility.from_dict(raw_compatibility)
                if raw_compatibility is not None
                else None
            ),
        )


@dataclass(frozen=True)
class ActionResultReport:
    event_id: str
    session_id: str
    device_id: str
    workflow_id: str
    workflow_version: str
    bundle_id: str
    step_index: int
    status: ReportStatus
    latency_ms: int
    occurred_at: datetime
    page_state: str | None = None
    target_id: str | None = None
    action: str | None = None
    frame_id: str | None = None
    retry_count: int = 0
    manual_takeover: bool = False
    error_code: str | None = None
    confidence: float | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.event_id, "event_id"),
            (self.session_id, "session_id"),
            (self.device_id, "device_id"),
            (self.workflow_id, "workflow_id"),
            (self.workflow_version, "workflow_version"),
            (self.bundle_id, "bundle_id"),
        ):
            require_identifier(value, name)
        parse_timestamp(self.occurred_at)
        if self.step_index < 0:
            raise ValueError("step_index must not be negative")
        if self.latency_ms < 0 or self.retry_count < 0:
            raise ValueError("latency_ms and retry_count must not be negative")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        for value, name in (
            (self.page_state, "page_state"),
            (self.target_id, "target_id"),
            (self.action, "action"),
            (self.frame_id, "frame_id"),
            (self.error_code, "error_code"),
        ):
            if value is not None:
                require_identifier(value, name)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "session_id": self.session_id,
            "device_id": self.device_id,
            "workflow_id": self.workflow_id,
            "workflow_version": self.workflow_version,
            "bundle_id": self.bundle_id,
            "step_index": self.step_index,
            "status": self.status.value,
            "latency_ms": self.latency_ms,
            "occurred_at": format_timestamp(self.occurred_at),
            "page_state": self.page_state,
            "target_id": self.target_id,
            "action": self.action,
            "frame_id": self.frame_id,
            "retry_count": self.retry_count,
            "manual_takeover": self.manual_takeover,
            "error_code": self.error_code,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "ActionResultReport":
        return cls(
            event_id=value["event_id"],
            session_id=value["session_id"],
            device_id=value["device_id"],
            workflow_id=value["workflow_id"],
            workflow_version=value["workflow_version"],
            bundle_id=value["bundle_id"],
            step_index=value["step_index"],
            status=ReportStatus(value["status"]),
            latency_ms=value["latency_ms"],
            occurred_at=parse_timestamp(value["occurred_at"]),
            page_state=value.get("page_state"),
            target_id=value.get("target_id"),
            action=value.get("action"),
            frame_id=value.get("frame_id"),
            retry_count=value.get("retry_count", 0),
            manual_takeover=value.get("manual_takeover", False),
            error_code=value.get("error_code"),
            confidence=value.get("confidence"),
        )


@dataclass(frozen=True)
class WorkflowRelease:
    bundle_id: str
    workflow: WorkflowDefinition
    models: tuple[ModelArtifact, ...]
    channel: str
    rollout_percent: int
    key_id: str
    signature: str
    payload_sha256: str
    package_url: str
    status: ReleaseStatus
    created_at: datetime
    published_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "bundle_id": self.bundle_id,
            "workflow": self.workflow.to_dict(),
            "models": [model.to_dict() for model in self.models],
            "channel": self.channel,
            "rollout_percent": self.rollout_percent,
            "key_id": self.key_id,
            "signature": self.signature,
            "payload_sha256": self.payload_sha256,
            "package_url": self.package_url,
            "status": self.status.value,
            "created_at": format_timestamp(self.created_at),
            "published_at": (
                format_timestamp(self.published_at) if self.published_at is not None else None
            ),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "WorkflowRelease":
        if value.get("schema_version") != 1:
            raise ValueError("unsupported release schema_version")
        return cls(
            bundle_id=value["bundle_id"],
            workflow=WorkflowDefinition.from_dict(value["workflow"]),
            models=tuple(ModelArtifact.from_dict(item) for item in value["models"]),
            channel=value["channel"],
            rollout_percent=value["rollout_percent"],
            key_id=value["key_id"],
            signature=value["signature"],
            payload_sha256=value["payload_sha256"],
            package_url=value["package_url"],
            status=ReleaseStatus(value["status"]),
            created_at=parse_timestamp(value["created_at"]),
            published_at=(
                parse_timestamp(value["published_at"])
                if value.get("published_at") is not None
                else None
            ),
        )


@dataclass(frozen=True)
class ExceptionCase:
    case_id: str
    event_id: str
    session_id: str
    device_id: str
    bundle_id: str
    reason: str
    status: ExceptionStatus
    frame_id: str | None
    target_id: str | None
    retry_count: int
    created_at: datetime
    updated_at: datetime
    resolution: str | None = None
