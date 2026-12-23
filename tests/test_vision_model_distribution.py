import unittest

from droidrun.tools.android.vision_model_distribution import (
    DeviceResolution,
    VisionModelCatalog,
    parse_device_resolution_report,
    resolution_error_response,
    resolution_success_response,
)


def catalog_document():
    return {
        "supportedApps": ["douyin", "other"],
        "models": [
            {
                "appId": "douyin",
                "modelId": "douyin__portrait_416x896",
                "version": "1.0.0",
                "engine": "onnxruntime",
                "url": "https://models.example/douyin-896.zip",
                "sha256": "a" * 64,
                "aspectBucket": {
                    "id": "portrait_416x896",
                    "aspectMin": 0.455,
                    "aspectMax": 0.473,
                },
            },
            {
                "appId": "other",
                "modelId": "other__portrait_416x896",
                "version": "1.0.0",
                "engine": "onnxruntime",
                "url": "https://models.example/other-896.zip",
                "sha256": "b" * 64,
                "aspectBucket": {
                    "id": "portrait_416x896",
                    "aspectMin": 0.455,
                    "aspectMax": 0.473,
                },
            },
            {
                "appId": "douyin",
                "modelId": "douyin__portrait_416x928",
                "version": "1.0.0",
                "engine": "onnxruntime",
                "url": "https://models.example/douyin-928.zip",
                "sha256": "c" * 64,
                "aspectBucket": {
                    "id": "portrait_416x928",
                    "aspectMin": 0.438,
                    "aspectMax": 0.455,
                },
            },
            {
                "appId": "unsupported",
                "modelId": "unsupported__portrait_416x896",
                "version": "1.0.0",
                "engine": "onnxruntime",
                "url": "https://models.example/unsupported-896.zip",
                "sha256": "d" * 64,
                "aspectBucket": {
                    "id": "portrait_416x896",
                    "aspectMin": 0.455,
                    "aspectMax": 0.473,
                },
            },
        ],
    }


class VisionModelDistributionTest(unittest.TestCase):
    def test_selects_all_supported_apps_for_matching_resolution(self):
        catalog = VisionModelCatalog.from_dict(catalog_document())

        selected = catalog.models_for_resolution(DeviceResolution(1080, 2340))

        self.assertEqual(
            ["douyin__portrait_416x896", "other__portrait_416x896"],
            [model.model_id for model in selected],
        )

    def test_does_not_filter_by_installed_packages(self):
        catalog = VisionModelCatalog.from_dict(catalog_document())

        selected = catalog.models_for_resolution(DeviceResolution(1080, 2400))

        self.assertEqual(["douyin__portrait_416x928"], [model.model_id for model in selected])

    def test_parses_resolution_and_builds_success_ack(self):
        resolution = parse_device_resolution_report({"width": 1080, "height": 2340})

        self.assertEqual(DeviceResolution(1080, 2340), resolution)
        self.assertEqual(
            {
                "id": "resolution-1",
                "status": "success",
                "result": {
                    "reported": True,
                    "width": 1080,
                    "height": 2340,
                },
            },
            resolution_success_response("resolution-1", resolution),
        )

    def test_rejects_invalid_resolution_and_builds_error_ack(self):
        for params in (
            {"width": 0, "height": 2340},
            {"width": 1080},
            {"width": True, "height": 2340},
            {"width": 99999, "height": 2340},
        ):
            with self.subTest(params=params):
                with self.assertRaises(ValueError):
                    parse_device_resolution_report(params)

        self.assertEqual(
            {
                "id": "resolution-2",
                "status": "error",
                "message": "invalid",
            },
            resolution_error_response("resolution-2", "invalid"),
        )


if __name__ == "__main__":
    unittest.main()
