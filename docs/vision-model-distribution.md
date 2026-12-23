# Resolution-Driven Vision Model Distribution

Portal reports its full-screen screenshot resolution once after a cold start.
The reverse host can use that resolution to request installation of every
vision model for every application supported by the current server policy.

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

The host acknowledges the report. Portal persists its reported state only
after receiving a successful response.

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
- `width / height` is inside `[aspectMin, aspectMax)`.

It does not query which applications are installed on the Portal device.

## Reverse host integration

```python
from droidrun.tools.android.reverse_portal_client import ReversePortalClient
from droidrun.tools.android.vision_model_distribution import VisionModelCatalog

catalog = VisionModelCatalog.from_file("vision-model-catalog.json")
client = ReversePortalClient(
    listen_url="ws://0.0.0.0:8765/reverse",
    vision_model_catalog=catalog,
)
await client.connect()
resolution = await client.wait_for_device_resolution()
```

After acknowledging the report, the host sends one
`vision/model/install` request with `activate=false` for each matching package.
Models are installed, not activated. Activation and App-specific routing remain
separate operations.
