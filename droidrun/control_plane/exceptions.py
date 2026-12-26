"""Policy and validation for the tightly constrained fallback path."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from typing import Any, Mapping, Protocol

from droidrun.control_plane.models import (
    ActionResultReport,
    ExceptionCase,
    ExceptionStatus,
    parse_timestamp,
    require_identifier,
    utc_now,
)


class ExceptionCaseFactory:
    TRIGGER_STATUSES = {
        "ambiguous",
        "unknown_page",
        "recognition_failure",
    }
    RETRY_TRIGGER_STATUSES = {"failed": 2, "wrong_page": 1}

    @classmethod
    def from_report(cls, report: ActionResultReport) -> ExceptionCase | None:
        status = report.status.value
        should_create = status in cls.TRIGGER_STATUSES
        if status in cls.RETRY_TRIGGER_STATUSES:
            should_create = report.retry_count >= cls.RETRY_TRIGGER_STATUSES[status]
        if not should_create:
            return None
        digest = hashlib.sha256(report.event_id.encode("utf-8")).hexdigest()[:24]
        now = utc_now()
        return ExceptionCase(
            case_id=f"exc-{digest}",
            event_id=report.event_id,
            session_id=report.session_id,
            device_id=report.device_id,
            bundle_id=report.bundle_id,
            reason=status,
            status=ExceptionStatus.OPEN,
            frame_id=report.frame_id,
            target_id=report.target_id,
            retry_count=report.retry_count,
            created_at=now,
            updated_at=now,
        )


@dataclass(frozen=True)
class FallbackProposal:
    """Schema accepted from the optional multimodal fallback analyzer."""

    command_id: str
    frame_id: str
    action: str
    target_id: str
    x: int
    y: int
    confidence: float
    expires_at: datetime
    app_id: str
    app_version: str
    model_version: str
    reason: str

    def __post_init__(self) -> None:
        for value, name in (
            (self.command_id, "command_id"),
            (self.frame_id, "frame_id"),
            (self.action, "action"),
            (self.target_id, "target_id"),
            (self.app_id, "app_id"),
            (self.model_version, "model_version"),
        ):
            require_identifier(value, name)
        if not self.app_version.strip() or not self.reason.strip():
            raise ValueError("app_version and reason must not be empty")
        if self.x < 0 or self.y < 0:
            raise ValueError("coordinates must not be negative")
        if not 0 <= self.confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        parse_timestamp(self.expires_at)


class FallbackAnalyzer(Protocol):
    async def analyze(self, case: Mapping[str, Any]) -> FallbackProposal | None: ...


@dataclass(frozen=True)
class ProposalDecision:
    accepted: bool
    requires_human: bool
    reasons: tuple[str, ...]

    @property
    def automatic_execution_allowed(self) -> bool:
        return self.accepted and not self.requires_human


class ControlledProposalValidator:
    """Validate LLM output before it can become a short-lived Portal command."""

    def __init__(self, minimum_confidence: float = 0.95) -> None:
        self.minimum_confidence = minimum_confidence

    def validate(
        self,
        case: Mapping[str, Any],
        proposal: FallbackProposal,
        release: Mapping[str, Any],
        screen_width: int,
        screen_height: int,
        now: datetime | None = None,
    ) -> ProposalDecision:
        reasons: list[str] = []
        current_time = parse_timestamp(now or utc_now())
        workflow = release["workflow"]
        target = next(
            (
                item
                for item in workflow["targets"]
                if item["target_id"] == proposal.target_id
            ),
            None,
        )
        if case.get("frame_id") != proposal.frame_id:
            reasons.append("frame_id mismatch or missing")
        if parse_timestamp(proposal.expires_at) <= current_time:
            reasons.append("proposal expired")
        if proposal.action not in workflow["allowed_actions"]:
            reasons.append("action is not in the workflow allowlist")
        if target is None:
            reasons.append("target is not part of the released workflow")
        if target is not None and case.get("target_id") not in {None, proposal.target_id}:
            reasons.append("target differs from the exception frame target")
        if proposal.app_id != workflow["app_id"]:
            reasons.append("app does not match the release")
        if proposal.app_version not in workflow["app_versions"]:
            reasons.append("app version is not compatible with the release")
        model_versions = {model["version"] for model in release["models"]}
        if proposal.model_version not in model_versions:
            reasons.append("model version is not part of the release")
        if not (0 <= proposal.x < screen_width and 0 <= proposal.y < screen_height):
            reasons.append("point is outside the reported screen")
        if proposal.confidence < self.minimum_confidence:
            reasons.append("confidence is below the fallback threshold")
        if screen_width < 1 or screen_height < 1:
            reasons.append("invalid screen dimensions")

        requires_human = target is not None and target.get("risk") == "high"
        return ProposalDecision(
            accepted=not reasons,
            requires_human=requires_human,
            reasons=tuple(reasons),
        )
