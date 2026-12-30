# Portal Signed Workflow Package Distribution Design

- Date: 2026-12-31
- Repository: `droidrun` control plane
- Related Portal specification: `droidrun-portal/docs/superpowers/specs/2026-12-27-portal-local-workflow-runtime-design.md`
- Status: implementation baseline for the first real workflow-package smoke path

## 1. Boundary

The control plane registers, signs and publishes immutable Portal workflow packages. It does not start, pause, cancel or otherwise remotely drive a Portal run. A Portal user or local schedule starts a run after the package is installed and activated.

This contract is separate from legacy `WorkflowRelease`. Legacy workflow registration/release endpoints keep their existing semantics.

## 2. Envelope and canonical signing

The published document is a flat JSON object. Signed fields are fixed by name and serialized with the existing control-plane `canonical_json` rules. The signature is Ed25519 over the canonical signed payload; `payload_sha256` is its lowercase SHA-256. Probability and normalized geometry values use integer basis points/PPM (`minimum_confidence_bps`, `x_ppm`, `y_ppm`, `width_ppm`, `height_ppm`) so both existing canonicalizers agree byte-for-byte.

Signed fields:

- `schema_version` = `1`
- `package_type` = `portal_workflow_package`
- `bundle_id`
- `workflow`
- `models`
- `environment_requirements`
- `issued_at_ms`
- `expires_at_ms`
- `channel`
- `rollout_percent`

Envelope fields outside the payload: `payload_sha256`, `key_id`, `signature`. `key_id` is the first 16 lowercase hex characters of SHA-256 over the raw 32-byte Ed25519 public key. `signature` is the URL-safe Base64 representation emitted by existing `SigningKey.sign`. Portal canonical verification accepts exactly the control-plane representation used by model bundles.

`bundle_id` is the Portal package id and is also the immutable URL leaf. Re-publishing the same id with different bytes fails.

## 3. Workflow package payload

`workflow` contains the Portal runtime definition:

- identity: `workflow_id`, `version`, `name`
- app compatibility: `app_package`, `supported_app_versions`, `entry_state`
- states: `states[]` with `id`, `match_all`, `anchors[]`
- anchors: `target_present` or `target_absent`, each with a `request`
- request: `target_id`, integer `minimum_confidence_bps` (0..10000), `locator`
- locator:
  - `kind: yolo`: exact model binding, `label`, explicit `roi` (`null` or integer PPM fields), `require_unique`
  - `kind: region_action_yolo`: exact model binding, `region_label`, `region_minimum_confidence_bps`, `action_label`, `require_unique: true`; the action is returned only when both the region and the single action button inside it are unique in the same observation frame
- steps: `id`, `from_state`, `action` (`TAP_TARGET`/`BACK`), optional target, `success_state`, optional `next_step_id`, `max_attempts`, `retry_while_source_state_confirmed`, `timeout_ms`, `effect_wait_ms`
- optional recovery rules and accepted inputs, using the same field semantics already modeled by Portal
- hard budgets: `max_steps`, `max_actions`, `max_recoveries`, `timeout_ms`

`models[]` lists every exact model binding required by a step or recovery target: `model_id`, `version`, `engine`, `sha256`. For this contract `sha256` is the installed model `model-artifact-v1` digest: SHA-256 of:

```text
"model-artifact-v1\n" + for each manifest file in sorted POSIX path order:
    path + NUL + manifest_file_sha256 + "\n"
```

This is the same digest Portal verifies before bound inference. It is distinct from the model ZIP transfer digest used by the existing model-bundle contract. A publisher must not emit a workflow package until the exact installed-artifact digest is available for every model.

`environment_requirements` contains `app_package`, `supported_app_versions`, `min_aspect_ratio_ppm`, `max_aspect_ratio_ppm`, `min_android_sdk`, `max_android_sdk`, `required_device_conditions`.

## 4. Validation and errors

The control plane rejects:

- duplicate/conflicting `bundle_id`
- unsupported schema/package type
- missing or unknown signed fields
- invalid identifiers, hashes, budgets, timestamps or rollout percentage
- model bindings not referenced consistently by the workflow
- an expiry not later than issue time
- a workflow package whose payload cannot be canonicalized

All validations happen before the package file and SQLite row are written. The publisher writes atomically and keeps immutable bytes. Tests use one fixed canonical vector shared by Python and Kotlin.

## 5. Portal consumption

Portal downloads the JSON document from the package URL, selects exactly the signed fields, canonicalizes them, checks `payload_sha256`, checks pinned `key_id`, verifies Ed25519, checks expected `bundle_id`, then projects the typed `WorkflowPackage`. Any failure rejects the entire package without partial install.

The control plane has no `workflow/invoke` route. A successful publish only makes the package available for Portal's local install/activate flow.
