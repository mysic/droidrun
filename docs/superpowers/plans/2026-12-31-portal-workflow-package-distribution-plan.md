# Portal Signed Workflow Package Distribution Implementation Plan

**Spec:** `docs/superpowers/specs/2026-12-31-portal-workflow-package-distribution-design.md`

**Goal:** publish one immutable, signed Portal workflow package from the control plane and consume the identical signed vector in Portal without changing legacy `WorkflowRelease` behavior.

### Task 1: Shared signed package contract and fixtures

**Requirements:** `WF-PKG-01`, `WF-PKG-02`; no remote `workflow/invoke`.

**Out of scope:** run execution, pause/cancel, result transport, model download.

**Files:** control `control_plane/workflow_packages.py`, `control_plane/signing.py`, tests; Portal canonical verifier/tests; shared fixture under both repositories.

- Add fixed canonical payload fixture containing one `TAP_TARGET` step, one YOLO model binding, start/done states and budgets.
- Python validates exact signed fields, model digest format and workflow invariants.
- Python signs/verifies the fixture with Ed25519 and writes `workflow-packages/<bundle_id>.json`.
- Kotlin verifies the same canonical bytes, digest, key id and Ed25519 signature, then projects a typed `WorkflowPackage`.
- Reject missing/unknown signed fields, bundle id mismatch, expired package and invalid model binding.

### Task 2: Control-plane persistence and operator entry

**Requirements:** immutable registration/publish, idempotent replay, no remote run.

**Files:** control `control_plane/store.py`, `control_plane/publisher.py`, `control_plane/service.py`, `control_plane/cli.py`, tests.

- Persist `bundle_id`, workflow identity/version, channel, rollout and exact signed document in a dedicated `portal_workflow_packages` table.
- Conflict on same `bundle_id` with different bytes; same bytes replay successfully.
- Publish to `workflow-packages/<bundle_id>.json` atomically.
- Add CLI `control workflow-package publish <payload.json> --channel --rollout`; never add an invoke command.

### Task 3: Portal ingest, verification and activation composition

**Requirements:** verify before install; full package rejected atomically.

**Files:** Portal `workflow/control/*`, `WorkflowPackageVerifier` adapter, Android package store composition; tests.

- Preserve the downloaded signed JSON document as the verification input.
- Convert only after signature and canonical digest pass.
- Reuse `AndroidWorkflowPackageStore`, `WorkflowPackageCatalog` and `WorkflowActivationCoordinator` with real environment/model/capability lookups.
- Expose explicit local install/activate APIs only; no remote invoke.

### Task 4: Portal local start and smoke workflow

**Requirements:** local user start, locked package snapshot, real observer/YOLO/verifier/action/evidence.

**Files:** Portal `WorkflowExecutionService`, runtime resources, `WorkflowInvocationService`/registry, tests; a single-step fixture workflow.

- Create a `runId` locally, accept one locked package snapshot and persist enough launch identity for recovery.
- Execute the real `WorkflowDefinition` in the background service under device lease.
- Use the real observer, bound YOLO locator, declarative verifier, action adapter and evidence store.
- Smoke test on an attached device with an installed matching model; do not claim success without device evidence.
