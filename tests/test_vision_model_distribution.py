import asyncio
import json
import tempfile
import unittest
import urllib.request
from unittest.mock import patch

import pytest

from droidrun.tools.android.device_resolution_store import (
    InMemoryDeviceResolutionStore,
    JsonDeviceResolutionStore,
)
from droidrun.tools.android.portal_activity_monitor import PortalActivityMonitor
from droidrun.tools.android.reverse_portal_client import ReversePortalClient
from droidrun.tools.android.vision_model_distribution import (
    DeviceResolution,
    VisionModelCatalog,
    installed_vision_models_success_response,
    parse_device_resolution_report,
    parse_installed_vision_models_report,
    resolution_error_response,
    resolution_success_response,
)


@pytest.fixture(autouse=True)
def _isolate_user_monitor_config(monkeypatch, tmp_path):
    import droidrun.monitor_config as monitor_config

    monkeypatch.setattr(
        monitor_config,
        "default_user_config_path",
        lambda: tmp_path / "missing-config.yaml",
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

    def test_selects_only_models_not_reported_as_installed(self):
        catalog = VisionModelCatalog.from_dict(catalog_document())
        installed = parse_installed_vision_models_report(
            {
                "models": [
                    {
                        "appId": "douyin",
                        "modelId": "douyin__portrait_416x896",
                        "version": "1.0.0",
                        "engine": "onnxruntime",
                    }
                ]
            }
        )

        selected = catalog.models_missing_for_resolution(
            DeviceResolution(1080, 2340),
            installed,
        )

        self.assertEqual(["other__portrait_416x896"], [model.model_id for model in selected])

    def test_installed_older_version_does_not_suppress_newer_catalog_model(self):
        catalog = VisionModelCatalog.from_dict(catalog_document())
        installed = parse_installed_vision_models_report(
            {
                "models": [
                    {
                        "appId": "douyin",
                        "modelId": "douyin__portrait_416x896",
                        "version": "0.9.0",
                        "engine": "onnxruntime",
                    }
                ]
            }
        )

        selected = catalog.models_missing_for_resolution(
            DeviceResolution(1080, 2340),
            installed,
        )

        self.assertEqual(
            ["douyin__portrait_416x896", "other__portrait_416x896"],
            [model.model_id for model in selected],
        )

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

    def test_parses_installed_models_report_and_builds_success_ack(self):
        report = parse_installed_vision_models_report(
            {
                "models": [
                    {
                        "appId": "other",
                        "modelId": "other__896",
                        "version": "1.0.0",
                        "engine": "onnxruntime",
                    },
                    {
                        "appId": "douyin",
                        "modelId": "douyin__896",
                        "version": "1.0.0",
                        "engine": "onnxruntime",
                    },
                    {
                        "appId": "douyin",
                        "modelId": "douyin__896",
                        "version": "1.0.0",
                        "engine": "onnxruntime",
                    },
                ]
            }
        )

        self.assertEqual(["douyin", "other"], list(report.app_ids))
        self.assertEqual(2, len(report.models))
        self.assertEqual(
            {
                "id": "models-1",
                "status": "success",
                "result": {
                    "reported": True,
                    "modelCount": 2,
                    "apps": ["douyin", "other"],
                },
            },
            installed_vision_models_success_response("models-1", report),
        )

    def test_rejects_invalid_installed_models_report(self):
        invalid_params = (
            None,
            {},
            {"models": "not-a-list"},
            {"models": [None]},
            {
                "models": [
                    {
                        "appId": "../escape",
                        "modelId": "model",
                        "version": "1.0.0",
                        "engine": "onnxruntime",
                    }
                ]
            },
            {
                "models": [
                    {
                        "appId": "douyin",
                        "modelId": "model",
                        "version": "1.0.0",
                        "engine": "unknown",
                    }
                ]
            },
        )
        for params in invalid_params:
            with self.subTest(params=params):
                with self.assertRaises(ValueError):
                    parse_installed_vision_models_report(params)

    def test_json_resolution_store_persists_per_device_and_ignores_unchanged_value(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = f"{directory}/nested/device_resolutions.json"
            first = JsonDeviceResolutionStore(state_path)

            self.assertTrue(first.save("phone-a", DeviceResolution(1080, 2340)))
            self.assertFalse(first.save("phone-a", DeviceResolution(1080, 2340)))
            self.assertTrue(first.save("phone-a", DeviceResolution(1080, 2400)))
            self.assertTrue(first.save("phone-b", DeviceResolution(1440, 3200)))

            reopened = JsonDeviceResolutionStore(state_path)
            self.assertEqual(
                DeviceResolution(1080, 2400),
                reopened.load("phone-a"),
            )
            self.assertEqual(
                DeviceResolution(1440, 3200),
                reopened.load("phone-b"),
            )
            self.assertIsNone(reopened.load("unknown"))


class PortalActivityMonitorTest(unittest.TestCase):
    def test_snapshots_redact_secrets_and_truncate_large_payloads(self):
        monitor = PortalActivityMonitor()

        monitor.record_message(
            direction="portal_to_control",
            message={
                "id": "request-1",
                "method": "keyboard/input",
                "params": {
                    "token": "do-not-show",
                    "authorization": "Bearer secret",
                    "base64_text": "x" * 9_000,
                },
            },
        )

        snapshot = monitor.snapshot()
        event = snapshot["events"][0]
        self.assertEqual("keyboard/input", event["summary"])
        self.assertEqual("***", event["data"]["params"]["token"])
        self.assertEqual("***", event["data"]["params"]["authorization"])
        self.assertIn("[9000 chars]", event["data"]["params"]["base64_text"])

    def test_http_dashboard_and_incremental_event_api(self):
        monitor = PortalActivityMonitor(port=0)
        try:
            url = monitor.start()
        except PermissionError as error:
            self.skipTest(f"Local socket creation is blocked in this sandbox: {error}")
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                self.assertIn("Portal ↔ 控制端实时监控", response.read().decode())
            monitor.record_connection(connected=True, device_id="phone-a")
            with urllib.request.urlopen(f"{url}/api/state?after=0", timeout=2) as response:
                first = json.loads(response.read())
            with urllib.request.urlopen(f"{url}/api/state?after=1", timeout=2) as response:
                second = json.loads(response.read())
        finally:
            monitor.stop()

        self.assertTrue(first["state"]["connected"])
        self.assertEqual("phone-a", first["state"]["device_id"])
        self.assertEqual(1, len(first["events"]))
        self.assertEqual([], second["events"])

    def test_config_file_starts_monitor(self):
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".yaml",
            encoding="utf-8",
        ) as config_file:
            config_file.write("monitor:\n  port: 0\n  open: false\n")
            config_file.flush()
            with patch.object(
                PortalActivityMonitor,
                "start",
                return_value="http://127.0.0.1:8766",
            ) as start:
                monitor = PortalActivityMonitor.from_config(
                    config_path=config_file.name,
                )
        self.assertIsNotNone(monitor)
        start.assert_called_once()


class ReversePortalInstalledModelsTest(unittest.IsolatedAsyncioTestCase):
    async def test_installed_report_is_subtracted_before_distribution(self):
        client = ReversePortalClient(
            "ws://127.0.0.1:0/reverse",
            vision_model_catalog=VisionModelCatalog.from_dict(catalog_document()),
            device_resolution_store=InMemoryDeviceResolutionStore(),
        )
        connection = RecordingConnection()
        installed_models: list[list[str]] = []

        async def record_install(models):
            installed_models.append([model.model_id for model in models])

        with patch.object(client, "_install_vision_models", side_effect=record_install):
            await client._handle_installed_vision_models_report(
                {
                    "id": "models-1",
                    "method": "device/vision-models/report",
                    "params": {
                        "models": [
                            {
                                "appId": "douyin",
                                "modelId": "douyin__portrait_416x896",
                                "version": "1.0.0",
                                "engine": "onnxruntime",
                            }
                        ]
                    },
                },
                connection,
            )
            await client._handle_device_resolution_report(
                {
                    "id": "resolution-1",
                    "method": "device/resolution/report",
                    "params": {"width": 1080, "height": 2340},
                },
                connection,
            )
            await asyncio.sleep(0)

        self.assertEqual(["other__portrait_416x896"], installed_models[0])
        self.assertEqual(2, len(connection.sent))
        self.assertEqual("success", connection.sent[0]["status"])
        self.assertEqual("resolution-1", connection.sent[1]["id"])

    async def test_installed_report_uses_resolution_already_cached_by_host(self):
        client = ReversePortalClient(
            "ws://127.0.0.1:0/reverse",
            vision_model_catalog=VisionModelCatalog.from_dict(catalog_document()),
            device_resolution_store=InMemoryDeviceResolutionStore(),
        )
        connection = RecordingConnection()
        client._device_resolution = DeviceResolution(1080, 2340)
        installed_models: list[list[str]] = []

        async def record_install(models):
            installed_models.append([model.model_id for model in models])

        with patch.object(client, "_install_vision_models", side_effect=record_install):
            # The host may already have a cached or restored resolution. The
            # installed snapshot must still trigger reconciliation against it.
            await client._handle_installed_vision_models_report(
                {
                    "id": "models-2",
                    "method": "device/vision-models/report",
                    "params": {
                        "models": [
                            {
                                "appId": "douyin",
                                "modelId": "douyin__portrait_416x896",
                                "version": "1.0.0",
                                "engine": "onnxruntime",
                            }
                        ]
                    },
                },
                connection,
            )
            await asyncio.sleep(0)

        self.assertEqual(["other__portrait_416x896"], installed_models[0])

    async def test_persisted_resolution_is_restored_for_empty_installed_snapshot(self):
        store = InMemoryDeviceResolutionStore()
        first_client = ReversePortalClient(
            "ws://127.0.0.1:0/reverse",
            device_resolution_store=store,
        )
        first_client._activate_device("phone-a")
        await first_client._handle_device_resolution_report(
            {
                "id": "resolution-1",
                "method": "device/resolution/report",
                "params": {"width": 1080, "height": 2340},
            },
            RecordingConnection(),
        )

        restarted_client = ReversePortalClient(
            "ws://127.0.0.1:0/reverse",
            vision_model_catalog=VisionModelCatalog.from_dict(catalog_document()),
            device_resolution_store=store,
        )
        restarted_client._activate_device("phone-a")
        connection = RecordingConnection()
        installed_models: list[list[str]] = []

        async def record_install(models):
            installed_models.append([model.model_id for model in models])

        with patch.object(
            restarted_client,
            "_install_vision_models",
            side_effect=record_install,
        ):
            await restarted_client._handle_installed_vision_models_report(
                {
                    "id": "models-empty",
                    "method": "device/vision-models/report",
                    "params": {"models": []},
                },
                connection,
            )
            await asyncio.sleep(0)

        self.assertEqual(DeviceResolution(1080, 2340), restarted_client.device_resolution)
        self.assertEqual(
            ["douyin__portrait_416x896", "other__portrait_416x896"],
            installed_models[0],
        )

    async def test_resolution_only_client_keeps_existing_distribution_behavior(self):
        client = ReversePortalClient(
            "ws://127.0.0.1:0/reverse",
            vision_model_catalog=VisionModelCatalog.from_dict(catalog_document()),
            device_resolution_store=InMemoryDeviceResolutionStore(),
        )
        connection = RecordingConnection()
        installed_models: list[list[str]] = []

        async def record_install(models):
            installed_models.append([model.model_id for model in models])

        with patch.object(client, "_install_vision_models", side_effect=record_install):
            await client._handle_device_resolution_report(
                {
                    "id": "resolution-1",
                    "method": "device/resolution/report",
                    "params": {"width": 1080, "height": 2340},
                },
                connection,
            )
            await asyncio.sleep(0)

        self.assertEqual(
            ["douyin__portrait_416x896", "other__portrait_416x896"],
            installed_models[0],
        )

    async def test_monitor_records_both_message_directions_and_decisions(self):
        monitor = PortalActivityMonitor()
        client = ReversePortalClient(
            "ws://127.0.0.1:0/reverse",
            device_resolution_store=InMemoryDeviceResolutionStore(),
            activity_monitor=monitor,
        )
        connection = RecordingConnection()

        await client._handle_message(
            json.dumps(
                {
                    "id": "models-empty",
                    "method": "device/vision-models/report",
                    "params": {"models": []},
                }
            ),
            connection,
        )

        events = monitor.events
        self.assertEqual(
            ["portal_to_control", "system", "control_to_portal"],
            [event.direction for event in events],
        )
        self.assertEqual("device/vision-models/report", events[0].summary)
        self.assertIn("0 个模型", events[1].summary)
        self.assertEqual("已安装模型清单的确认响应", events[2].summary)
        self.assertEqual([], monitor.snapshot()["state"]["installed_models"])


class RecordingConnection:
    def __init__(self):
        self.sent = []

    async def send(self, payload):
        self.sent.append(json.loads(payload))


if __name__ == "__main__":
    unittest.main()
