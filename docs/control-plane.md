# Deterministic backend control plane

The default control path uses signed HTTPS workflow/model packages. Portal
performs normal recognition and bounded workflow execution locally. The backend
publishes signed packages and consumes batched results. Persistent WebSocket
model pushes and per-click multimodal LLM agent planning are no longer startup
dependencies.

## Startup boundary

Install the control plane with no legacy Agent dependencies and start it:

```text
uv sync
uv run droidrun serve
```

The default environment contains only `click`, `cryptography`, `rich` and
`textual`. LlamaIndex, MCP, device drivers, multi-provider LLM SDKs and legacy
telemetry are installed only when the retained `legacy` extra is requested:

```text
uv sync --extra legacy
uv run --extra legacy droidrun legacy --help
```

`droidrun serve` starts `droidrun.cli.tui.ControlPlaneTUI`. It does not import or
start the legacy Agent, Macro, MCP, LLM provider or device-driver modules.

Legacy modules remain at their original paths. `droidrun/__init__.py` and
`droidrun/cli/__init__.py` use lazy exports so existing SDK imports continue to
work without being triggered by the control plane.

## Backend responsibilities

- Register immutable workflow definitions and model artifact metadata.
- Publish a workflow plus compatible models as an immutable bundle.
- Bind the bundle to an Ed25519 signature, key ID, SHA-256 digest, channel and
  rollout percentage.
- Write the signed JSON package to a static public directory that an HTTPS
  reverse proxy or CDN serves. Model artifacts remain HTTPS objects addressed
  by URL and SHA-256 in the signed manifest.
- Publish lifecycle changes as separately signed status sidecars so an immutable
  release package never has to be overwritten when it is deprecated or revoked.
- Ingest idempotent batched action reports and aggregate success, retry, manual
  takeover, status and p50/p95/p99 latency metrics by workflow, release and
  device.
- Record an audit trail for registration, publication, deprecation, revocation
  and exception resolution.
- Open exceptions only for ambiguous/unknown/recognition failures or failures
  that reach their retry threshold.
- Validate an optional multimodal fallback proposal against frame identity,
  expiry, action allowlist, target, App/model versions, coordinate bounds and
  confidence. High-risk targets always require human review.

The local implementation stores control metadata in SQLite. Its default state
directory is `$XDG_STATE_HOME/droidrun` or `~/.local/state/droidrun`.

Relevant environment variables:

| Variable | Purpose |
|---|---|
| `DROIDRUN_CONTROL_STATE_DIR` | Override the complete local state directory |
| `DROIDRUN_CONTROL_DB` | Override the SQLite database path |
| `DROIDRUN_SIGNING_KEY` | Override the local Ed25519 private key path |

Publisher settings are read from the `control_plane` section of `config.yaml`
in the control-side project root, not environment variables:

```yaml
control_plane:
  package_root: ~/.local/state/droidrun/public
  package_base_url: http://192.168.1.20:8080/droidrun
```

`package_base_url` accepts both `http://` and `https://`. Its scheme, host,
port and path prefix are used verbatim for release, status and model URLs.
When a model registration JSON omits `uri`, the control plane generates:

```text
<package_base_url>/models/<model_id>/<version>/model.onnx
```

That generated raw `.onnx` entry, and any other raw or legacy model entry
without the install metadata below, is explicitly manual-only. It is not
eligible for automatic installation.

## Signed model install compatibility

A model entry used for automatic installation points to the installable ZIP
and declares the package format and device compatibility. For example:

```json
{
  "model_id": "coins-detector",
  "version": "m4",
  "app_id": "com.example.coins",
  "app_versions": ["1.2.0", "1.2.1"],
  "runtime": "onnxruntime",
  "uri": "https://packages.example.test/droidrun/models/coins-detector/m4/coins-detector-m4.zip",
  "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "size_bytes": 2000000,
  "input_width": 416,
  "input_height": 416,
  "labels": ["home.enter_reward", "reward.claim"],
  "package_format": "vision-zip-v1",
  "compatibility": {
    "platforms": ["android"],
    "aspect_ratio_min_ppm": 455000,
    "aspect_ratio_max_ppm": 473000
  }
}
```

For an installable model entry, `uri`, `sha256` and `size_bytes` describe the
ZIP artifact itself, not the files inside it. `package_format` is currently
limited to `vision-zip-v1`. `compatibility.platforms` currently only accepts
`android`, with unique non-empty platform values. Its aspect-ratio bounds are
integer parts per million and must satisfy
`0 < aspect_ratio_min_ppm < aspect_ratio_max_ppm <= 1_000_000`.

Both `package_format` and `compatibility` are covered by the bundle signature.
They are optional so existing raw/legacy registrations and immutable bundles
retain their exact signed bytes; entries that omit them remain verifiable and
usable manually, but are not eligible for automatic installation.

For an `http://` base URL, `droidrun serve` also starts a small read-only file
server on the URL's host and port. The URL path is the mount prefix. For
example:

```yaml
control_plane:
  package_root: ~/.local/state/droidrun/public
  package_base_url: http://127.0.0.1:8080/models
```

This publishes `package_root/model.onnx` at
`http://127.0.0.1:8080/models/model.onnx` and
`package_root/releases/<bundle>.json` at
`http://127.0.0.1:8080/models/releases/<bundle>.json`. The server supports
`GET`, `HEAD` and single byte ranges for resumable downloads. It exposes no
directory listings, hidden files or paths outside `package_root`.

An `https://` base URL does not start this plaintext server. Configure a local
`http://` URL only when the control process should serve the files directly;
keep `https://` when TLS is terminated by a reverse proxy or CDN.

The browser monitor is optional and uses only the default control-plane
dependencies. Add this section to the same config file:

```yaml
monitor:
  port: 8766
  open: true
```

Monitor settings are read only from this file, not from environment variables.
The page shows signed packages, result reports, catalog registrations and
exception changes. It incrementally reads the same SQLite database, so activity
written by separate operator CLI processes appears without adding a write
endpoint to the HTTP server. See
[portal-activity-monitor.md](portal-activity-monitor.md).

## Operator commands

Register immutable inputs from JSON:

```text
uv run droidrun control workflow register workflow.json
uv run droidrun control model register model.json
```

Publish a signed bundle:

```text
uv run droidrun control release publish \
  --workflow coins@v3 --model coins-detector@m4 \
  --channel stable --rollout 100 --bundle-id coins-v3-m4
```

Ingest a batch of JSON reports, or a JSON array:

```text
uv run droidrun control results ingest reports.jsonl
uv run droidrun control report
uv run droidrun control exception list
uv run droidrun control exception resolve CASE_ID "confirmed by operator"
```

Withdraw a release without changing already published signatures:

```text
uv run droidrun control release deprecate BUNDLE_ID --reason "superseded"
uv run droidrun control release revoke BUNDLE_ID --reason "incorrect model"
```

## TUI information architecture

The TUI is read-only operational visibility. State changes are auditable CLI or
service operations; refresh in the TUI with `r`.

1. **Overview**: published bundle count, sessions, terminal steps, success rate,
   P95 latency, open exceptions, signing key ID and public package prefix.
2. **Overview / recent results**: time, device, workflow version, step, result
   classification, latency and retries.
3. **Release center**: bundle ID, workflow version, model versions, channel,
   rollout, lifecycle status and live signature verification.
4. **Workflow and model catalog**: App/version compatibility, entry state,
   target count, action allowlist, model runtime, digest and HTTPS artifact.
5. **Metrics and audit**: success/retry/manual-takeover rates, latency
   percentiles, status distribution, per-workflow/device groups and the
   append-only operational audit trail.
6. **Exception queue**: case, time, device, release, trigger reason, status,
   retry count and operator resolution.

The TUI deliberately has no natural-language command box, step budget, model
provider switcher, reasoning-mode shortcut or Agent log stream.
