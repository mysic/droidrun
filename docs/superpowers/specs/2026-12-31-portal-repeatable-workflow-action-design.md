# Portal Repeatable Workflow Action and Local Exit Contract

- Date: 2026-12-31
- Status: design specification for review; implementation is not yet authorized
- Repository: `droidrun` control plane
- Portal consumer: `droidrun-portal/docs/superpowers/specs/2026-12-31-portal-execution-planning-scheduling-design.md`
- Runtime authority: `droidrun-portal/docs/superpowers/specs/2026-12-27-portal-local-workflow-runtime-design.md`

## 1. Boundary

Portal needs repeatable signed workflows for activities such as watching videos. The workflow package must declare deterministic, bounded steps, while a Portal user decides whether a local execution plan treats the workflow as a fixed-slot duration item or a window-quota item.

The control plane does not create, start or modify Portal execution plans. It only signs the workflow body and hard limits. Portal adds a user-selected local exit deadline that may end a run earlier; it never extends the signed limits.

This document extends schema version 1 without changing existing v1 package meaning. New packages using the actions and fields below use `schema_version: 2`. Portal continues to verify and project v1 packages unchanged.

## 2. New signed workflow fields

### 2.1 Actions

Version 2 adds `SWIPE_UP` to the normal step action set:

- `TAP_TARGET`: requires a target;
- `BACK`: forbids a target;
- `SWIPE_UP`: forbids a target and does not carry coordinates.

`SWIPE_UP` is a built-in semantic gesture. Portal derives the gesture from the current observation dimensions and confines it to the central, non-system portion of the target App. The package cannot choose start/end pixels, arbitrary directions, duration, distance or repetition count inside the action.

The action is permitted only in normal workflow steps. It is not added to recovery actions in this schema version. A package that places `SWIPE_UP` in a recovery rule is rejected as a whole.

### 2.2 Bounded random wait before an action

A normal step may carry `wait_before` with exactly:

```json
{
  "kind": "uniform_random_ms",
  "minimum_ms": 6000,
  "maximum_ms": 12000
}
```

Constraints:

- `wait_before` is optional and may be `null` or omitted.
- When present, it is allowed only on `SWIPE_UP`.
- Both bounds are integers in `0..86400000`.
- `maximum_ms` must be greater than or equal to `minimum_ms`.
- The values are part of the signed step and copied exactly into Portal's bound workflow definition.
- Each execution of the step draws a fresh integer uniformly from the inclusive range.
- Waiting consumes elapsed-time budget but is not an action and does not consume `max_actions` or `max_steps`.
- The runtime persists the selected value and its range before waiting. Recovery or process restart uses the same selected value for that attempt rather than resampling and extending the wait.

Video duration cannot currently be used as a generic wait input. Portal workflow observation has no reliable cross-App media-duration or playback-position source, and accessibility range information is not guaranteed for video, live streams or advertisements. No `wait_for_video_duration` field is added.

### 2.3 Repetition

No new loop opcode is required. A signed step graph may use its existing `next_step_id` edges, including a self-loop or cycle. Repetition remains bounded by the signed hard limits:

- `max_steps`;
- `max_actions`;
- `max_recoveries`;
- workflow `timeout_ms`;
- each step's `timeout_ms`.

A package intended for Portal duration planning must provide enough signed `max_steps`, `max_actions` and `timeout_ms` for the maximum duration Portal is allowed to configure. The control-plane publisher must make this maximum discoverable from those signed values; it must not emit duration metadata that contradicts them.

## 3. Portal-local exit

Portal execution planning may pass a local exit deadline to a local invocation. The effective runtime deadline is the earlier of the fixed slot boundary, optional plan expiry and signed workflow deadline.

More precisely, the caller computes `local_exit_at_ms` as the earlier of the fixed slot boundary and optional plan expiry. The runtime accepts it only when it is no later than the run deadline already established from the signed workflow timeout. A caller cannot pass a later deadline to extend signed authority.

The deadline is invocation-local and is not added to the signed package or reported to the control plane as a new remote command.

At a local exit boundary:

- a pending random wait ends without dispatching the following swipe;
- no new localization-dependent action is dispatched after the boundary;
- an already dispatched action is not forcibly cut off; the runtime records its result, obtains the required post-action evidence and then ends safely;
- the terminal result records a normal local-policy exit reason distinct from timeout, budget exhaustion, action failure and postcondition failure;
- the decision, local deadline and selected random wait are present in durable execution evidence.

If the workflow finishes normally before the local deadline, the normal completion reason remains authoritative unless the caller explicitly records that the local policy also reached its boundary.

## 4. Validation and compatibility

The control plane rejects a v2 package when:

- a step action is not one of `TAP_TARGET`, `BACK` or `SWIPE_UP`;
- a normal `SWIPE_UP` step declares a target;
- `SWIPE_UP` appears in recovery rules;
- `wait_before` has missing, unknown or non-integer fields;
- wait bounds are outside the allowed range or reversed;
- `wait_before` appears on any action other than `SWIPE_UP`;
- a cycle or next-step reference does not resolve inside the signed definition;
- budgets cannot cover the definition's declared actions.

`BACK` and `TAP_TARGET` retain version 1 semantics. The canonical signed fields of the flat envelope remain unchanged; compatibility is selected by the signed `schema_version` and `package_type` pair.

Portal must reject the complete v2 package before install or activation if it cannot project every declared action, wait policy, state, locator and recovery rule.

## 5. Safety

- `SWIPE_UP` uses no package-supplied coordinates and passes through the same final device mutation and lease gates as other workflow actions.
- The action still requires a current observation and confirmed source state before dispatch.
- The action result is accepted dispatch evidence only. Step success still requires a fresh post-action observation and the declared success state.
- Random wait does not change action allowance, retry count, state requirements or total deadlines.
- Portal duration planning can only shorten the signed deadline. The signed budgets remain the upper bound for every local policy.
- An indeterminate or failed swipe is not automatically replayed to fill remaining planned time.

## 6. Shared test vector

A common v2 canonical fixture contains:

- a `video_feed` state;
- a self-looping `watch-next-video` step using `SWIPE_UP`;
- `wait_before.kind = uniform_random_ms` with `6000..12000`;
- no target on the swipe;
- a signed model binding used by the source state;
- explicit hard budgets.

Python and Kotlin tests canonicalize the same unsigned payload, check the same Ed25519 vector and projection, and reject the same invalid mutations. The fixture does not assert device behavior.

Real-device acceptance must use Portal execution evidence showing the selected wait, dispatch, fresh post-action observation and safe local exit. ADB may be used only as test transport or evidence reader, never to supply the swipe itself.
