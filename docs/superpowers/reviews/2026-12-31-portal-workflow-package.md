# Signed Portal Workflow Package Publish Record

- Date: 2026-12-31
- Spec: `docs/superpowers/specs/2026-12-31-portal-workflow-package-distribution-design.md`
- Plan: `docs/superpowers/plans/2026-12-31-portal-workflow-package-distribution-plan.md`

## Implemented

- Added the independent `portal_workflow_package` contract in `control_plane/workflow_packages.py`; legacy `WorkflowRelease` semantics were not changed.
- Signed payload fields are exact, integer-only and canonicalized with the existing `canonical_json`.
- Workflow, states/anchors, steps, model bindings, environment requirements, budgets and expiry are validated before signing.
- Added immutable SQLite storage, atomic static publishing under `workflow-packages/<bundle_id>.json`, service API and `droidrun control workflow-package publish`.
- Publish API signs/publishes/stores only; it has no Portal start or `workflow/invoke` capability.
- Fixed signed vector is shared with Portal and is verified by both canonicalizers and Ed25519 implementations.

## Verification

- `uv run pytest -q tests/test_control_plane.py tests/test_portal_workflow_packages.py`: 38 passed.

## Remaining

- Portal real-device install/run smoke test is blocked by no connected device.
