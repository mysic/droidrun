# Resolution-Driven Vision Model Distribution

> **Status: optional compatibility path**
>
> This document describes the retained reverse-Portal WebSocket path. It is not
> the default control-plane startup path: `uv sync` does not install its
> dependencies and `uv run droidrun serve` does not start `ReversePortalClient`
> or schedule model installation.
>
> Use it only for historical compatibility, development diagnostics, or a
> separately evaluated Route B deployment:
>
> ```bash
> uv sync --extra legacy
> uv run --extra legacy python -m droidrun.tools.android.portal_activity_monitor --help
> ```
>
> The current default path publishes immutable, signed workflow/model packages
> over HTTPS and is documented in [control-plane.md](control-plane.md).

On every cold start, Portal reports the vision model packages already installed
on the device and its full-screen screenshot resolution. The reverse host
persists the resolution per device and combines it with the installed snapshot
to request only the missing packages for applications supported by the current
server policy and the device's aspect ratio.

## Report protocol

Portal sends:

```json
{
  "id": "display-resolution-uuid",
  "method": "device/resolution/report",
  "params": {
    "width": 1080,
    "height": 2340
  }
}
```

The host acknowledges the report. A successful response stops repeated sends
only for the current Portal process; every later cold start reports again.

Portal also sends its installed model snapshot before the resolution report:

```json
{
  "id": "installed-vision-models-uuid",
  "method": "device/vision-models/report",
  "params": {
    "models": [
      {
        "appId": "douyin",
        "modelId": "douyin__portrait_416x896",
        "version": "1.0.0",
        "engine": "onnxruntime"
      }
    ]
  }
}
```

The installed-model report is sent once per cold start after a successful
acknowledgement. An empty `models` array is valid. Portal retries the snapshot
after a failed response or connection close before the acknowledgement arrives.
The snapshot is held in memory and is not persisted across cold starts.

## Model catalog

A catalog contains the server-supported applications and downloadable model
packages:

```json
{
  "supportedApps": ["douyin", "another_app"],
  "models": [
    {
      "appId": "douyin",
      "modelId": "douyin__portrait_416x896",
      "version": "1.0.0",
      "engine": "onnxruntime",
      "url": "https://models.example/douyin-896.zip",
      "sha256": "64-lowercase-hex-characters",
      "aspectBucket": {
        "id": "portrait_416x896",
        "aspectMin": 0.455,
        "aspectMax": 0.473
      }
    }
  ]
}
```

The host selects a model when:

- its `appId` is present in `supportedApps`;
- `width / height` is inside `[aspectMin, aspectMax)`;
- its `(appId, modelId, version)` is not in Portal's installed-model report.

The host replaces its in-process installed/scheduled set with each received
snapshot, so a model removed from Portal can be downloaded again while a model
already installed or requested is not sent repeatedly. The host still does not
query which applications are installed on the Portal device.

Display resolutions are persisted per Portal `X-Device-ID` in
`<platform user config directory>/droidrun/device_resolutions.json`. When a
reverse connection opens, the host restores that device's resolution before
processing its reports. Saving an unchanged resolution is a no-op; the server
still sends a success acknowledgement. A changed value replaces the persisted
entry and triggers distribution reconciliation.

## Reverse host integration

```python
from droidrun.tools.android.device_resolution_store import JsonDeviceResolutionStore
from droidrun.tools.android.reverse_portal_client import ReversePortalClient
from droidrun.tools.android.vision_model_distribution import VisionModelCatalog

catalog = VisionModelCatalog.from_file("vision-model-catalog.json")
client = ReversePortalClient(
    listen_url="ws://0.0.0.0:8765/reverse",
    vision_model_catalog=catalog,
    device_resolution_store=JsonDeviceResolutionStore(),  # optional; default
)
await client.connect()
resolution = await client.wait_for_device_resolution()
installed = await client.wait_for_installed_vision_models()
```

After acknowledging the reports, the host sends one
`vision/model/install` request with `activate=false` for each matching package.
Models are installed, not activated. Activation and App-specific routing remain
separate operations.

For live inspection of these reports, model decisions, requests, and responses,
see [Portal Activity Monitor](portal-activity-monitor.md).
