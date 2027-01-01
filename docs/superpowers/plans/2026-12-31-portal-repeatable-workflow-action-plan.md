# Portal Repeatable Workflow Action Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement task-by-task. Steps use `- [ ]` tracking.

**Goal:** Add signed random-wait `SWIPE_UP` steps and invocation-local safe duration exits for repeatable Portal workflows.

**Architecture:** The control plane validates and signs `schema_version=2` workflow packages. Portal projects the same vector into its bounded definition, persists random wait samples, dispatches a targetless built-in upward swipe through the existing mutation gate, and treats an earlier Portal-local deadline as normal completion.

**Tech Stack:** Python control-plane validation/pytest; Kotlin/JVM Portal domain/runtime; Android accessibility gesture adapter; shared canonical JSON vector.

**Spec:** [`docs/superpowers/specs/2026-12-31-portal-repeatable-workflow-action-design.md`](../specs/2026-12-31-portal-repeatable-workflow-action-design.md)

## Global Constraints

- Version 1 package meaning does not change; only v2 packages may use `SWIPE_UP` and `wait_before`.
- `SWIPE_UP` is targetless, carries no coordinates, and is not a recovery action.
- `wait_before` is `uniform_random_ms` with integer `0 <= minimum_ms <= maximum_ms <= 86400000`.
- Portal persists the selected wait before waiting; restart does not resample it.
- Portal-local exit can only shorten signed deadlines and is a normal terminal reason.
- No control-plane remote invoke or run-control endpoint is added.

### Task 1: Control-plane v2 signing contract

**Requirements:** shared contract sections 2–4.

**Files:** Modify `droidrun/control_plane/workflow_packages.py`, `tests/fixtures/portal_workflow_package.json`, `tests/test_portal_workflow_packages.py`; add a v2 canonical fixture.

**Interfaces:** `validate_portal_workflow_payload()` accepts v2 `SWIPE_UP` steps with optional `wait_before`; v1 rejection behavior remains unchanged.

- [ ] Add failing tests that v1 still rejects `SWIPE_UP`, v2 accepts it without a target, and reversed/out-of-range waits or `wait_before` on `TAP_TARGET` fail.
- [ ] Run `uv run pytest -q tests/test_portal_workflow_packages.py`; confirm failures are due to missing schema v2 support.
- [ ] Implement v2 validation and stable canonical fixture; assert Python signature/verification and no implicit target coords.
- [ ] Run the test file and existing control-plane regressions.

### Task 2: Portal projection and codec

**Requirements:** shared contract sections 2–4.

**Files:** Modify `app/src/main/java/com/droidrun/portal/workflow/model/WorkflowDefinition.kt`, `control/release/PortalWorkflowPackageVerifier.kt`, `workflow/integration/storage/WorkflowPackageJsonCodec.kt`; add model/verifier/codec tests.

**Interfaces:** `WorkflowAction.SWIPE_UP`; `WorkflowWaitBefore.UniformRandomMs(minimumMs, maximumMs)`; projection accepts the shared v2 vector and keeps v1 packages valid.

- [ ] Add failing Kotlin tests for v2 acceptance, unknown wait kind rejection, target on swipe rejection, and round-trip codec of wait bounds.
- [ ] Run targeted Gradle tests and confirm missing action/wait types.
- [ ] Implement domain types, verifier projection, and codec.
- [ ] Run model, package verifier, codec, and signed-ingress tests.

### Task 3: Persisted wait, local exit, and safe runtime completion

**Requirements:** shared contract sections 2.2, 3, and 5.

**Files:** Modify `workflow/model/WorkflowExecutionCursor.kt`, `workflow/runtime/WorkflowRunner.kt`, `workflow/port/WorkflowPorts.kt`, `workflow/integration/storage/WorkflowExecutionCursorJsonCodec.kt`, `workflow/integration/runtime/LocalWorkflowRunExecutor.kt`; add runtime/deadline/codec tests.

**Interfaces:** runtime accepts `localExitAtMs?`; injectable random and wait ports; cursor stores `pendingWaitMinimumMs`, `pendingWaitMaximumMs`, and `selectedWaitMs`.

- [ ] Add failing tests for inclusive uniform sampling, one sample per attempt, restart using the saved sample, no swipe when the local deadline expires during wait, and normal `LOCAL_POLICY_DURATION` completion.
- [ ] Run targeted runtime/deadline tests and confirm failures.
- [ ] Implement persistent sample state and deadline-aware waiting without changing signed budgets.
- [ ] Run all workflow runtime/deadline/codec tests.

### Task 4: Android built-in upward swipe

**Requirements:** shared contract sections 2.1 and 5.

**Files:** Modify `workflow/integration/device/AccessibilityWorkflowActionExecutor.kt`, `workflow/integration/runtime/LocalWorkflowRunExecutor.kt`, `workflow/integration/runtime/WorkflowRuntimeResources.kt`, `service/GestureController.kt`; add adapter and wiring tests.

**Interfaces:** injected safe-center `swipeUp` dispatch uses the existing lease/mutation gate; action counts against the shared action budget and still requires fresh post-action verification.

- [ ] Add failing tests proving targetless swipe dispatch, rejection before an observation is current, no bypass of the mutation gate, and exactly one accepted gesture per attempt.
- [ ] Implement the built-in gesture geometry and runtime wiring without arbitrary coordinates.
- [ ] Run adapter, lease, runner, and architecture tests.
- [ ] Publish a test-only v2 `看视频` package through the control CLI and record real-device evidence for wait, swipe, post-state and local exit; never use ADB to supply the swipe.

### Task 5: Cross-repository acceptance

- [ ] Verify the same v2 fixture is accepted and mutated identically by Python and Kotlin.
- [ ] Run `uv run pytest -q tests/test_portal_workflow_packages.py tests/test_control_plane.py`.
- [ ] Run the Portal workflow test suite and targeted Android instrumentation.
- [ ] Write a review record with commands, outputs, package digest, model digest and device evidence.
