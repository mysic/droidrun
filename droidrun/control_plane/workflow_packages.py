"""Signed Portal workflow-package contract, separate from legacy releases."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Any, Mapping

from droidrun.control_plane.signing import SigningKey, canonical_json


PACKAGE_TYPE = "portal_workflow_package"
SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = {1, 2}
SIGNED_FIELDS = (
    "schema_version",
    "package_type",
    "bundle_id",
    "workflow",
    "models",
    "environment_requirements",
    "issued_at_ms",
    "expires_at_ms",
    "channel",
    "rollout_percent",
)
ENVELOPE_FIELDS = SIGNED_FIELDS + ("payload_sha256", "key_id", "signature")

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_MODEL_IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_APP_PACKAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class PortalWorkflowPackageError(ValueError):
    """Raised when a workflow package violates the shared signed contract."""


@dataclass(frozen=True)
class VerifiedPortalWorkflowPackage:
    bundle_id: str
    key_id: str
    payload_sha256: str
    document: dict[str, Any]


def portal_workflow_payload(document: Mapping[str, Any]) -> dict[str, Any]:
    return {
        field: deepcopy(document[field])
        for field in SIGNED_FIELDS
    }


def validate_portal_workflow_payload(document: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(document, Mapping):
        raise PortalWorkflowPackageError("workflow package must be an object")
    unknown = set(document) - set(SIGNED_FIELDS)
    if unknown:
        raise PortalWorkflowPackageError(
            f"unknown workflow package fields: {', '.join(sorted(unknown))}"
        )
    missing = [field for field in SIGNED_FIELDS if field not in document]
    if missing:
        raise PortalWorkflowPackageError(
            f"missing workflow package fields: {', '.join(missing)}"
        )
    payload = portal_workflow_payload(document)
    schema_version = _require_int(
        payload,
        "schema_version",
        allowed=SUPPORTED_SCHEMA_VERSIONS,
    )
    if payload["package_type"] != PACKAGE_TYPE:
        raise PortalWorkflowPackageError("package_type must be portal_workflow_package")
    _require_identifier(payload["bundle_id"], "bundle_id")
    _require_identifier(payload["channel"], "channel")
    _require_int(payload, "rollout_percent", minimum=0, maximum=100)
    issued = _require_int(payload, "issued_at_ms", minimum=0, maximum=9_223_372_036_854_775_807)
    expires = _require_int(payload, "expires_at_ms", minimum=0, maximum=9_223_372_036_854_775_807)
    if expires <= issued:
        raise PortalWorkflowPackageError("expires_at_ms must be later than issued_at_ms")

    models = payload["models"]
    if not isinstance(models, list) or not models:
        raise PortalWorkflowPackageError("models must be a non-empty array")
    model_keys: set[tuple[str, str, str, str]] = set()
    for index, raw in enumerate(models):
        if not isinstance(raw, Mapping):
            raise PortalWorkflowPackageError(f"models[{index}] must be an object")
        if set(raw) != {"model_id", "version", "engine", "sha256"}:
            raise PortalWorkflowPackageError(f"models[{index}] has invalid fields")
        model_id = raw["model_id"]
        if not isinstance(model_id, str) or not _MODEL_IDENTIFIER.fullmatch(model_id):
            raise PortalWorkflowPackageError(f"models[{index}].model_id is invalid")
        version = raw["version"]
        if not isinstance(version, str) or not version.strip():
            raise PortalWorkflowPackageError(f"models[{index}].version is invalid")
        engine = raw["engine"]
        if engine not in {"litert", "onnxruntime", "ncnn"}:
            raise PortalWorkflowPackageError(f"models[{index}].engine is invalid")
        digest = raw["sha256"]
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise PortalWorkflowPackageError(f"models[{index}].sha256 is invalid")
        model_keys.add((model_id, version, engine, digest))
    if len(model_keys) != len(models):
        raise PortalWorkflowPackageError("models must be unique")

    workflow = payload["workflow"]
    if not isinstance(workflow, Mapping):
        raise PortalWorkflowPackageError("workflow must be an object")
    required_workflow = {
        "workflow_id",
        "version",
        "name",
        "app_package",
        "supported_app_versions",
        "entry_state",
        "states",
        "steps",
        "max_steps",
        "max_actions",
        "max_recoveries",
        "timeout_ms",
    }
    optional_workflow = {"recovery_rules", "accepted_inputs"}
    if not required_workflow.issubset(workflow) or set(workflow) - required_workflow - optional_workflow:
        raise PortalWorkflowPackageError("workflow fields do not match the shared contract")
    _require_identifier(workflow["workflow_id"], "workflow.workflow_id")
    if not isinstance(workflow["version"], str) or not workflow["version"].strip():
        raise PortalWorkflowPackageError("workflow.version is invalid")
    if not isinstance(workflow["name"], str) or not workflow["name"].strip():
        raise PortalWorkflowPackageError("workflow.name is invalid")
    if not isinstance(workflow["app_package"], str) or not _APP_PACKAGE.fullmatch(workflow["app_package"]):
        raise PortalWorkflowPackageError("workflow.app_package is invalid")
    _require_identifier(workflow["entry_state"], "workflow.entry_state")
    for field, minimum, maximum in (
        ("max_steps", 1, 10_000),
        ("max_actions", 1, 10_000),
        ("max_recoveries", 1, 10_000),
        ("timeout_ms", 1, 9_223_372_036_854_775_807),
    ):
        _require_int(workflow, field, minimum=minimum, maximum=maximum)

    _require_string_list(workflow["supported_app_versions"], "workflow.supported_app_versions")
    states = workflow["states"]
    if not isinstance(states, list) or not states:
        raise PortalWorkflowPackageError("workflow.states must be a non-empty array")
    state_ids: set[str] = set()
    for index, state in enumerate(states):
        if not isinstance(state, Mapping) or set(state) != {"id", "match_all", "anchors"}:
            raise PortalWorkflowPackageError(f"workflow.states[{index}] is invalid")
        state_id = state["id"]
        _require_identifier(state_id, f"workflow.states[{index}].id")
        if state_id in state_ids:
            raise PortalWorkflowPackageError("workflow state ids must be unique")
        state_ids.add(state_id)
        if not isinstance(state["match_all"], bool):
            raise PortalWorkflowPackageError("workflow state match_all must be boolean")
        if not isinstance(state["anchors"], list) or not state["anchors"]:
            raise PortalWorkflowPackageError("workflow state anchors must be non-empty")
        for anchor in state["anchors"]:
            _validate_anchor(anchor, model_keys)
    if workflow["entry_state"] not in state_ids:
        raise PortalWorkflowPackageError("workflow.entry_state is not declared")

    steps = workflow["steps"]
    if not isinstance(steps, list) or not steps:
        raise PortalWorkflowPackageError("workflow.steps must be non-empty")
    step_ids: set[str] = set()
    for index, step in enumerate(steps):
        _validate_step(step, index, state_ids, model_keys, schema_version)
        step_id = step["id"]
        if step_id in step_ids:
            raise PortalWorkflowPackageError("workflow step ids must be unique")
        step_ids.add(step_id)
    for step in steps:
        if step.get("next_step_id") is not None and step["next_step_id"] not in step_ids:
            raise PortalWorkflowPackageError("workflow next_step_id is not declared")
    if sum(1 for step in steps if step["from_state"] == workflow["entry_state"]) != 1:
        raise PortalWorkflowPackageError("entry state must identify exactly one starting step")

    _validate_environment(payload["environment_requirements"], workflow)
    return payload


def sign_portal_workflow_package(
    unsigned: Mapping[str, Any],
    signing_key: SigningKey,
) -> dict[str, Any]:
    payload = validate_portal_workflow_payload(unsigned)
    signature, digest = signing_key.sign(payload)
    document = {
        **payload,
        "payload_sha256": digest,
        "key_id": signing_key.key_id,
        "signature": signature,
    }
    if not verify_portal_workflow_package(document, signing_key):
        raise RuntimeError("newly signed workflow package failed verification")
    return document


def verify_portal_workflow_package(
    document: Mapping[str, Any],
    signing_key: SigningKey,
) -> bool:
    if not isinstance(document, Mapping) or set(document) != set(ENVELOPE_FIELDS):
        return False
    if document.get("key_id") != signing_key.key_id:
        return False
    try:
        signed_payload = portal_workflow_payload(document)
        validate_portal_workflow_payload(signed_payload)
        canonical_json(document)
    except (PortalWorkflowPackageError, TypeError, ValueError):
        return False
    signature = document.get("signature")
    digest = document.get("payload_sha256")
    if not isinstance(signature, str) or not isinstance(digest, str):
        return False
    return signing_key.verify(
        signed_payload,
        signature,
        digest,
    )


def _validate_anchor(anchor: Any, model_keys: set[tuple[str, str, str, str]]) -> None:
    if not isinstance(anchor, Mapping) or set(anchor) != {"kind", "request"}:
        raise PortalWorkflowPackageError("state anchor is invalid")
    if anchor["kind"] not in {"target_present", "target_absent"}:
        raise PortalWorkflowPackageError("state anchor kind is invalid")
    _validate_target_request(anchor["request"], model_keys)


def _validate_target_request(
    request: Any,
    model_keys: set[tuple[str, str, str, str]],
) -> None:
    if not isinstance(request, Mapping):
        raise PortalWorkflowPackageError("target request must be an object")
    required = {"target_id", "minimum_confidence_bps", "locator"}
    if not required.issubset(request):
        raise PortalWorkflowPackageError("target request is missing fields")
    _require_identifier(request["target_id"], "target_id")
    _require_int(request, "minimum_confidence_bps", minimum=0, maximum=10_000)
    locator = request["locator"]
    if not isinstance(locator, Mapping):
        raise PortalWorkflowPackageError("target locator must be an object")
    kind = locator.get("kind")
    if kind == "yolo":
        allowed_locator = {"kind", "model", "label", "roi", "require_unique"}
        if set(locator) != allowed_locator:
            raise PortalWorkflowPackageError("yolo locator fields are invalid")
        if not isinstance(locator["label"], str) or not locator["label"].strip():
            raise PortalWorkflowPackageError("yolo label is invalid")
        if not isinstance(locator["require_unique"], bool):
            raise PortalWorkflowPackageError("require_unique must be boolean")
        if locator["roi"] is not None:
            _validate_normalized_roi(locator["roi"])
    elif kind == "region_action_yolo":
        if set(locator) != {
            "kind",
            "model",
            "region_label",
            "region_minimum_confidence_bps",
            "action_label",
            "require_unique",
        }:
            raise PortalWorkflowPackageError("region action locator fields are invalid")
        _require_identifier(locator["region_label"], "region_label")
        _require_identifier(locator["action_label"], "action_label")
        if locator["region_label"] == locator["action_label"]:
            raise PortalWorkflowPackageError("region and action labels must differ")
        _require_int(
            locator,
            "region_minimum_confidence_bps",
            minimum=0,
            maximum=10_000,
        )
        if locator["require_unique"] is not True:
            raise PortalWorkflowPackageError(
                "region action locator requires require_unique=true"
            )
    else:
        raise PortalWorkflowPackageError("unsupported target locator")

    model = locator["model"]
    if not isinstance(model, Mapping):
        raise PortalWorkflowPackageError("target model binding is invalid")
    key = (model.get("model_id"), model.get("version"), model.get("engine"), model.get("sha256"))
    if key not in model_keys:
        raise PortalWorkflowPackageError("target model binding is not declared in models")


def _validate_normalized_roi(roi: Any) -> None:
    if not isinstance(roi, Mapping) or set(roi) != {
        "x_ppm",
        "y_ppm",
        "width_ppm",
        "height_ppm",
    }:
        raise PortalWorkflowPackageError("normalized roi is invalid")
    for name in ("x_ppm", "y_ppm", "width_ppm", "height_ppm"):
        _require_int(roi, name, minimum=0, maximum=1_000_000)
    if (
        roi["x_ppm"] + roi["width_ppm"] > 1_000_000
        or roi["y_ppm"] + roi["height_ppm"] > 1_000_000
        or roi["width_ppm"] <= 0
        or roi["height_ppm"] <= 0
    ):
        raise PortalWorkflowPackageError("normalized roi bounds are invalid")


def _validate_step(
    step: Any,
    index: int,
    state_ids: set[str],
    model_keys: set[tuple[str, str, str, str]],
    schema_version: int,
) -> None:
    if not isinstance(step, Mapping):
        raise PortalWorkflowPackageError(f"workflow.steps[{index}] is invalid")
    required = {
        "id",
        "from_state",
        "action",
        "success_state",
        "next_step_id",
        "max_attempts",
        "retry_while_source_state_confirmed",
        "timeout_ms",
        "effect_wait_ms",
    }
    optional = {"target"}
    if schema_version >= 2:
        optional.add("wait_before")
    if not required.issubset(step) or set(step) - required - optional:
        raise PortalWorkflowPackageError(f"workflow.steps[{index}] fields are invalid")
    _require_identifier(step["id"], "step.id")
    if step["from_state"] not in state_ids or step["success_state"] not in state_ids:
        raise PortalWorkflowPackageError("step states are not declared")
    action = step["action"]
    supported_actions = {"TAP_TARGET", "BACK"}
    if schema_version >= 2:
        supported_actions.add("SWIPE_UP")
    if action not in supported_actions:
        raise PortalWorkflowPackageError("step action is unsupported")
    if action == "TAP_TARGET":
        if "target" not in step or step["target"] is None:
            raise PortalWorkflowPackageError("TAP_TARGET requires target")
        _validate_target_request(step["target"], model_keys)
    elif action == "BACK" and step.get("target") is not None:
        raise PortalWorkflowPackageError("BACK must not declare target")
    elif action == "SWIPE_UP":
        if step.get("target") is not None:
            raise PortalWorkflowPackageError("SWIPE_UP must not declare target")
        wait_before = step.get("wait_before")
        if wait_before is not None:
            _validate_wait_before(wait_before)
    if action != "SWIPE_UP" and step.get("wait_before") is not None:
        raise PortalWorkflowPackageError("wait_before is only supported on SWIPE_UP")
    _require_int(step, "max_attempts", minimum=1, maximum=10)
    _require_int(step, "timeout_ms", minimum=1, maximum=9_223_372_036_854_775_807)
    _require_int(step, "effect_wait_ms", minimum=0, maximum=9_223_372_036_854_775_807)
    if not isinstance(step["retry_while_source_state_confirmed"], bool):
        raise PortalWorkflowPackageError("retry flag must be boolean")


def _validate_wait_before(value: Any) -> None:
    if not isinstance(value, Mapping) or set(value) != {
        "kind",
        "minimum_ms",
        "maximum_ms",
    }:
        raise PortalWorkflowPackageError("wait_before fields are invalid")
    if value["kind"] != "uniform_random_ms":
        raise PortalWorkflowPackageError("unsupported wait_before kind")
    minimum_ms = value["minimum_ms"]
    maximum_ms = value["maximum_ms"]
    for name, item in (("minimum_ms", minimum_ms), ("maximum_ms", maximum_ms)):
        if isinstance(item, bool) or not isinstance(item, int):
            raise PortalWorkflowPackageError(f"wait_before.{name} must be an integer")
        if item < 0 or item > 86_400_000:
            raise PortalWorkflowPackageError(
                f"wait_before.{name} must be between 0 and 86400000"
            )
    if maximum_ms < minimum_ms:
        raise PortalWorkflowPackageError(
            "wait_before.maximum_ms must be greater than or equal to minimum_ms"
        )


def _validate_environment(requirements: Any, workflow: Mapping[str, Any]) -> None:
    if not isinstance(requirements, Mapping):
        raise PortalWorkflowPackageError("environment_requirements must be an object")
    required = {
        "app_package",
        "supported_app_versions",
        "min_aspect_ratio_ppm",
        "max_aspect_ratio_ppm",
        "min_android_sdk",
        "max_android_sdk",
        "required_device_conditions",
    }
    if set(requirements) != required:
        raise PortalWorkflowPackageError("environment_requirements fields are invalid")
    if requirements["app_package"] != workflow["app_package"]:
        raise PortalWorkflowPackageError("environment app_package must match workflow")
    if list(requirements["supported_app_versions"]) != list(workflow["supported_app_versions"]):
        raise PortalWorkflowPackageError("environment app versions must match workflow")
    min_ratio = _require_int(requirements, "min_aspect_ratio_ppm", minimum=1, maximum=10_000_000)
    max_ratio = _require_int(requirements, "max_aspect_ratio_ppm", minimum=1, maximum=10_000_000)
    if max_ratio < min_ratio:
        raise PortalWorkflowPackageError("aspect ratio bounds are invalid")
    min_sdk = _require_int(requirements, "min_android_sdk", minimum=1, maximum=10_000)
    max_sdk = _require_int(requirements, "max_android_sdk", minimum=1, maximum=10_000)
    if max_sdk < min_sdk:
        raise PortalWorkflowPackageError("android sdk bounds are invalid")
    _require_string_list(
        requirements["required_device_conditions"],
        "environment_requirements.required_device_conditions",
        allow_empty=True,
    )


def _require_identifier(value: Any, name: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise PortalWorkflowPackageError(f"{name} must be a safe identifier")
    return value


def _require_int(
    value: Mapping[str, Any],
    name: str,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
    allowed: set[int] | None = None,
) -> int:
    item = value[name]
    if isinstance(item, bool) or not isinstance(item, int):
        raise PortalWorkflowPackageError(f"{name} must be an integer")
    if allowed is not None and item not in allowed:
        raise PortalWorkflowPackageError(f"{name} is unsupported")
    if minimum is not None and item < minimum:
        raise PortalWorkflowPackageError(f"{name} is below minimum")
    if maximum is not None and item > maximum:
        raise PortalWorkflowPackageError(f"{name} exceeds maximum")
    return item


def _require_string_list(
    value: Any,
    name: str,
    *,
    allow_empty: bool = False,
) -> None:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise PortalWorkflowPackageError(f"{name} must be a non-empty array")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise PortalWorkflowPackageError(f"{name} contains an invalid string")
