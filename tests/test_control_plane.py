from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import sys
import tomllib

import pytest

from droidrun.control_plane.exceptions import FallbackProposal
from droidrun.control_plane.models import (
    ExceptionStatus,
    ModelArtifact,
    ModelCompatibility,
    ReleaseStatus,
    ReportStatus,
    RiskLevel,
    TargetDefinition,
    WorkflowDefinition,
    WorkflowRelease,
    utc_now,
)
from droidrun.control_plane.publisher import StaticHttpsPackagePublisher
from droidrun.control_plane.service import (
    ControlPlaneService,
    SyncUnavailableError,
    create_default_service,
)
from droidrun.control_plane.signing import (
    SigningKey,
    release_payload,
    verify_release_document,
)
from droidrun.control_plane.store import ControlPlaneStore


@pytest.fixture
def service(tmp_path: Path) -> ControlPlaneService:
    return ControlPlaneService(
        ControlPlaneStore(tmp_path / "control.sqlite3"),
        SigningKey.generate(),
        StaticHttpsPackagePublisher(
            tmp_path / "public",
            "https://packages.example.test/droidrun",
        ),
    )


def workflow() -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="coins",
        version="v3",
        name="Daily coins",
        app_id="com.example.coins",
        app_versions=("1.2.0", "1.2.1"),
        entry_state="home",
        states=("home", "reward"),
        targets=(
            TargetDefinition("home.enter_reward", "home", RiskLevel.LOW),
            TargetDefinition("reward.claim", "reward", RiskLevel.HIGH),
        ),
        allowed_actions=frozenset({"tap", "wait", "back"}),
        max_steps=25,
        timeout_seconds=120,
    )


def model(app_versions: tuple[str, ...] = ("1.2.0", "1.2.1")) -> dict:
    return {
        "model_id": "coins-detector",
        "version": "m4",
        "app_id": "com.example.coins",
        "app_versions": list(app_versions),
        "runtime": "onnxruntime",
        "uri": "https://packages.example.test/models/coins-m4.onnx",
        "sha256": "a" * 64,
        "size_bytes": 2_000_000,
        "input_width": 416,
        "input_height": 416,
        "labels": ["home.enter_reward", "reward.claim"],
    }


def model_artifact(
    *,
    app_id: str = "com.example.coins",
    version: str = "1.8.0",
) -> dict:
    bucket_id = "portrait_416x896"
    return {
        "app_id": app_id,
        "aspect_bucket": bucket_id,
        "model_id": f"{app_id}__{bucket_id}",
        "version": version,
        "runtime": "onnxruntime",
        "uri": (
            f"https://packages.example.test/models/{app_id}/"
            f"{version}/model-package.zip"
        ),
        "sha256": "b" * 64,
        "size_bytes": 3_000_000,
        "input_width": 416,
        "input_height": 896,
        "package_format": "vision-zip-v1",
        "compatibility": {
            "platforms": ["android"],
            "aspect_ratio_min_ppm": 455000,
            "aspect_ratio_max_ppm": 473000,
        },
    }


def published(service: ControlPlaneService):
    service.register_workflow(workflow())
    service.register_model(model())
    return service.publish_bundle(
        "coins",
        "v3",
        [("coins-detector", "m4")],
        bundle_id="coins-v3-m4",
        channel="stable",
        rollout_percent=25,
    )


def test_publisher_accepts_http_and_preserves_configured_base_url(
    tmp_path: Path,
) -> None:
    publisher = StaticHttpsPackagePublisher(
        tmp_path / "public",
        "http://192.0.2.10:8080/custom/prefix",
    )

    assert (
        publisher.url_for("coins-v3-m4")
        == "http://192.0.2.10:8080/custom/prefix/releases/coins-v3-m4.json"
    )


def test_model_artifact_accepts_http_download_uri() -> None:
    payload = model()
    payload["uri"] = "http://models.example.test/coins-m4.onnx"

    artifact = ModelArtifact.from_dict(payload)

    assert artifact.uri == "http://models.example.test/coins-m4.onnx"


def test_model_package_metadata_is_in_the_signed_release(
    service: ControlPlaneService,
) -> None:
    service.register_workflow(workflow())
    service.register_model(
        {
            **model(),
            "package_format": "vision-zip-v1",
            "compatibility": {
                "platforms": ["android"],
                "aspect_ratio_min_ppm": 455000,
                "aspect_ratio_max_ppm": 473000,
            },
        }
    )

    release = service.publish_bundle(
        "coins",
        "v3",
        [("coins-detector", "m4")],
    )
    document = release.to_dict()

    assert document["models"][0]["package_format"] == "vision-zip-v1"
    assert document["models"][0]["compatibility"] == {
        "platforms": ["android"],
        "aspect_ratio_min_ppm": 455000,
        "aspect_ratio_max_ppm": 473000,
    }
    assert verify_release_document(document, service.signing_key)
    document["models"][0]["compatibility"]["aspect_ratio_max_ppm"] = 999999
    assert not verify_release_document(document, service.signing_key)


@pytest.mark.parametrize(
    ("package_format", "platforms", "min_ppm", "max_ppm"),
    [
        ("vision-zip-v1", ["android"], 0, 473000),
        ("vision-zip-v1", ["android"], 455000, 455000),
        ("vision-zip-v1", ["android"], 455000, 1_000_001),
        ("vision-zip-v1", [""], 455000, 473000),
        ("vision-zip-v1", [], 455000, 473000),
        ("vision-zip-v1", ["android", "android"], 455000, 473000),
        ("vision-zip-v1", ["ios"], 455000, 473000),
        ("unknown-package-format", ["android"], 455000, 473000),
    ],
)
def test_model_package_metadata_rejects_invalid_values(
    service: ControlPlaneService,
    package_format: str,
    platforms: list[str],
    min_ppm: int,
    max_ppm: int,
) -> None:
    with pytest.raises(ValueError):
        service.register_model(
            {
                **model(),
                "package_format": package_format,
                "compatibility": {
                    "platforms": platforms,
                    "aspect_ratio_min_ppm": min_ppm,
                    "aspect_ratio_max_ppm": max_ppm,
                },
            }
        )


def test_model_package_metadata_accepts_supported_boundaries() -> None:
    artifact = ModelArtifact.from_dict(
        {
            **model(),
            "package_format": "vision-zip-v1",
            "compatibility": {
                "platforms": ["android"],
                "aspect_ratio_min_ppm": 1,
                "aspect_ratio_max_ppm": 1_000_000,
            },
        }
    )

    assert artifact.package_format == "vision-zip-v1"
    assert artifact.compatibility == ModelCompatibility(
        platforms=("android",),
        aspect_ratio_min_ppm=1,
        aspect_ratio_max_ppm=1_000_000,
    )


def test_dashboard_lists_only_canonical_model_artifacts(
    service: ControlPlaneService,
) -> None:
    service.register_model(model())
    service.register_model_artifact(model_artifact(version="1.8.0"))
    service.register_model_artifact(model_artifact(version="1.9.0"))
    service.register_model_artifact(
        model_artifact(app_id="com.example.other", version="2.0.0")
    )

    snapshot = service.dashboard_snapshot()

    assert [
        (item["model_id"], item["version"], item["app_id"])
        for item in snapshot["models"]
    ] == [
        ("com.example.coins__portrait_416x896", "1.8.0", "com.example.coins"),
        ("com.example.coins__portrait_416x896", "1.9.0", "com.example.coins"),
        ("com.example.other__portrait_416x896", "2.0.0", "com.example.other"),
    ]
    assert all("aspect_bucket" in item for item in snapshot["models"])


def test_store_migrates_and_removes_the_legacy_models_table(tmp_path: Path) -> None:
    database = tmp_path / "control.sqlite3"
    legacy_model = model()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE models (
                model_id TEXT NOT NULL,
                version TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (model_id, version)
            )
            """
        )
        connection.execute(
            "INSERT INTO models (model_id, version, payload, created_at) VALUES (?, ?, ?, ?)",
            (
                legacy_model["model_id"],
                legacy_model["version"],
                json.dumps(legacy_model),
                "2026-12-26T00:00:00Z",
            ),
        )

    store = ControlPlaneStore(database)
    assert store.get_release_model("coins-detector", "m4") == legacy_model

    # Initialization is idempotent after the old table has been removed.
    ControlPlaneStore(database)
    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert "models" not in tables
    assert "legacy_workflow_models" in tables


def test_fresh_store_does_not_create_the_legacy_models_table(tmp_path: Path) -> None:
    database = tmp_path / "control.sqlite3"
    ControlPlaneStore(database)

    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert "models" not in tables
    assert "legacy_workflow_models" in tables


def test_model_package_metadata_is_omitted_for_legacy_models() -> None:
    artifact = ModelArtifact.from_dict(model())

    assert artifact.package_format is None
    assert artifact.compatibility is None
    assert "package_format" not in artifact.to_dict()
    assert "compatibility" not in artifact.to_dict()


def test_pre_feature_bundle_fixture_remains_unchanged_and_verifiable() -> None:
    fixture = {
        "schema_version": 1,
        "bundle_id": "legacy-v1",
        "workflow": {
            "workflow_id": "coins",
            "version": "v1",
            "name": "Daily coins",
            "app_id": "com.example.coins",
            "app_versions": ["1.0.0"],
            "entry_state": "home",
            "states": ["home"],
            "targets": [
                {
                    "target_id": "home.claim",
                    "page_state": "home",
                    "risk": "low",
                }
            ],
            "allowed_actions": ["tap"],
            "max_steps": 25,
            "timeout_seconds": 120,
        },
        "models": [
            {
                "model_id": "coins-detector",
                "version": "m1",
                "app_id": "com.example.coins",
                "app_versions": ["1.0.0"],
                "runtime": "onnxruntime",
                "uri": "https://packages.example.test/models/coins-m1.onnx",
                "sha256": "a" * 64,
                "size_bytes": 2_000_000,
                "input_width": 416,
                "input_height": 416,
                "labels": ["home.claim"],
            }
        ],
        "channel": "stable",
        "rollout_percent": 100,
        "key_id": "56475aa75463474c",
        "signature": (
            "PZXhtX3EEmgPmpnYezF6OpnBCLWrMPC3eyvPNWITxbQfkfo-nkwagEPuCJDG8dPz"
            "DeJViW-MtWK_XruCOE3IDw=="
        ),
        "payload_sha256": ("d2ec54c41fe03154ef52e8659a998d1048b385ac7fb5cd95d860d4fc490f6b48"),
        "package_url": "https://packages.example.test/releases/legacy-v1.json",
        "status": "published",
        "created_at": "2026-01-01T00:00:00Z",
        "published_at": "2026-01-01T00:00:00Z",
    }

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    signing_key = SigningKey(Ed25519PrivateKey.from_private_bytes(bytes(range(32))))

    assert WorkflowRelease.from_dict(fixture).to_dict() == fixture
    assert verify_release_document(fixture, signing_key)


def test_default_service_reads_package_publisher_settings_from_project_root_yaml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "control_plane:\n"
        f"  package_root: {tmp_path / 'configured-public'}\n"
        "  package_base_url: http://192.0.2.10:8080/droidrun\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "droidrun.control_plane.configuration.default_user_config_path",
        lambda: config_path,
    )
    monkeypatch.setenv("DROIDRUN_CONTROL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DROIDRUN_PACKAGE_ROOT", str(tmp_path / "ignored-root"))
    monkeypatch.setenv(
        "DROIDRUN_PACKAGE_BASE_URL",
        "https://ignored.example.test/ignored",
    )

    service = create_default_service()

    assert service.publisher.root == (tmp_path / "configured-public").resolve()
    assert service.publisher.public_base_url == "http://192.0.2.10:8080/droidrun/"


def test_default_service_uses_signing_key_path_relative_to_project_yaml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key_path = tmp_path / "keys" / "test-signing-key.json"
    key = SigningKey.load_or_create(key_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "control_plane:\n"
        "  signing_key: keys/test-signing-key.json\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "droidrun.control_plane.configuration.default_user_config_path",
        lambda: config_path,
    )
    monkeypatch.setenv("DROIDRUN_CONTROL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("DROIDRUN_SIGNING_KEY", raising=False)

    service = create_default_service()

    assert service.signing_key.key_id == key.key_id
    assert service.signing_key.public_key_bytes() == key.public_key_bytes()


def test_signing_key_environment_override_takes_precedence_over_project_yaml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured_key_path = tmp_path / "configured-key.json"
    configured_key = SigningKey.load_or_create(configured_key_path)
    override_key_path = tmp_path / "override-key.json"
    override_key = SigningKey.load_or_create(override_key_path)
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "control_plane:\n"
        "  signing_key: configured-key.json\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "droidrun.control_plane.configuration.default_user_config_path",
        lambda: config_path,
    )
    monkeypatch.setenv("DROIDRUN_CONTROL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DROIDRUN_SIGNING_KEY", str(override_key_path))

    service = create_default_service()

    assert service.signing_key.key_id == override_key.key_id
    assert service.signing_key.key_id != configured_key.key_id


def test_control_plane_default_config_path_is_project_root() -> None:
    from droidrun.config_paths import control_root
    from droidrun.control_plane.configuration import default_user_config_path

    assert default_user_config_path() == control_root() / "config.yaml"


def test_register_model_uses_configured_base_url_when_uri_is_omitted(
    tmp_path: Path,
) -> None:
    service = ControlPlaneService(
        ControlPlaneStore(tmp_path / "control.sqlite3"),
        SigningKey.generate(),
        StaticHttpsPackagePublisher(
            tmp_path / "public",
            "http://192.0.2.10:8080/custom/prefix",
        ),
    )
    payload = model()
    payload.pop("uri")

    registered = service.register_model(payload)

    assert registered.uri == (
        "http://192.0.2.10:8080/custom/prefix/"
        "models/coins-detector/m4/model.onnx"
    )


def report(
    index: int,
    status: ReportStatus,
    *,
    latency: int,
    retry: int = 0,
    target: str = "home.enter_reward",
    frame: str = "frame-1",
) -> dict:
    return {
        "event_id": f"event-{index}",
        "session_id": "session-1",
        "device_id": "device-1",
        "workflow_id": "coins",
        "workflow_version": "v3",
        "bundle_id": "coins-v3-m4",
        "step_index": index,
        "status": status.value,
        "latency_ms": latency,
        "occurred_at": (utc_now() + timedelta(seconds=index)).isoformat(),
        "page_state": "home",
        "target_id": target,
        "frame_id": frame,
        "retry_count": retry,
    }


def test_publish_writes_immutable_verifiable_https_package(
    service: ControlPlaneService,
    tmp_path: Path,
) -> None:
    release = published(service)

    package = tmp_path / "public" / "releases" / "coins-v3-m4.json"
    document = json.loads(package.read_text(encoding="utf-8"))
    assert document["bundle_id"] == release.bundle_id
    assert document["package_url"].startswith("https://")
    assert verify_release_document(document, service.signing_key)
    assert service.verify_release("coins-v3-m4")

    tampered = dict(document)
    tampered["rollout_percent"] = 100
    assert not verify_release_document(tampered, service.signing_key)

    service.change_release_status(
        "coins-v3-m4", ReleaseStatus.REVOKED, reason="bad model"
    )
    assert service.verify_release("coins-v3-m4")
    assert service.store.get_release("coins-v3-m4")["status"] == "revoked"
    status_document = json.loads(
        (tmp_path / "public" / "status" / "coins-v3-m4.json").read_text(
            encoding="utf-8"
        )
    )
    status_payload = {
        key: status_document[key]
        for key in ("bundle_id", "status", "updated_at", "reason")
    }
    assert status_document["status"] == "revoked"
    assert service.signing_key.verify(
        status_payload,
        status_document["signature"],
        status_document["payload_sha256"],
    )
    assert json.loads(package.read_text(encoding="utf-8"))["status"] == "published"
    assert [item["event_type"] for item in service.store.list_audit()][:2] == [
        "release.revoked",
        "release.published",
    ]


def test_publish_rejects_incompatible_app_versions(service: ControlPlaneService) -> None:
    service.register_workflow(workflow())
    service.register_model(model(app_versions=("9.0.0",)))
    with pytest.raises(ValueError, match="no compatible app version"):
        service.publish_bundle(
            "coins", "v3", [("coins-detector", "m4")], bundle_id="bad"
        )


def test_results_are_idempotent_aggregated_and_open_only_policy_exceptions(
    service: ControlPlaneService,
) -> None:
    published(service)
    reports = [
        report(0, ReportStatus.SUCCESS, latency=100),
        report(1, ReportStatus.LOADING, latency=900, retry=1),
        report(2, ReportStatus.RECOGNITION_FAILURE, latency=200, frame="frame-2"),
        report(3, ReportStatus.FAILED, latency=300, retry=1),
        report(4, ReportStatus.FAILED, latency=400, retry=2),
    ]
    summary = service.ingest_reports(reports)
    assert summary.received == 5
    assert summary.inserted == 5
    assert summary.exceptions_created == 2

    duplicate = service.ingest_reports(reports[:2])
    assert duplicate.inserted == 0
    assert duplicate.duplicates == 2

    metrics = service.metrics()
    assert metrics["reports"] == 5
    assert metrics["terminal_steps"] == 4
    assert metrics["success_rate"] == 0.25
    assert metrics["retry_rate"] == 0.5
    assert metrics["latency_ms"]["p50"] == 250
    assert metrics["latency_ms"]["p95"] == 385
    assert {item["reason"] for item in service.list_exceptions()} == {
        "recognition_failure",
        "failed",
    }


def test_fallback_is_schema_checked_and_high_risk_requires_human(
    service: ControlPlaneService,
) -> None:
    published(service)
    service.ingest_reports(
        [
            report(
                0,
                ReportStatus.AMBIGUOUS,
                latency=200,
                target="reward.claim",
                frame="frame-42",
            )
        ]
    )
    case = service.list_exceptions()[0]
    valid = FallbackProposal(
        command_id="cmd-1",
        frame_id="frame-42",
        action="tap",
        target_id="reward.claim",
        x=500,
        y=900,
        confidence=0.98,
        expires_at=utc_now() + timedelta(seconds=30),
        app_id="com.example.coins",
        app_version="1.2.1",
        model_version="m4",
        reason="unique matching claim button",
    )
    decision = service.validate_fallback_proposal(
        case["case_id"], valid, screen_width=1080, screen_height=2400
    )
    assert decision.accepted
    assert decision.requires_human
    assert not decision.automatic_execution_allowed

    invalid = FallbackProposal(
        command_id="cmd-2",
        frame_id="old-frame",
        action="open_script",
        target_id="reward.claim",
        x=1200,
        y=900,
        confidence=0.4,
        expires_at=utc_now() - timedelta(seconds=1),
        app_id="com.example.other",
        app_version="0",
        model_version="old",
        reason="unsafe proposal",
    )
    rejected = service.validate_fallback_proposal(
        case["case_id"], invalid, screen_width=1080, screen_height=2400
    )
    assert not rejected.accepted
    assert len(rejected.reasons) >= 7

    updated = service.resolve_exception(
        case["case_id"],
        status=ExceptionStatus.RESOLVED,
        resolution="operator confirmed",
    )
    assert updated["status"] == "resolved"


def test_tui_package_does_not_import_legacy_chat_app() -> None:
    sys.modules.pop("droidrun.cli.tui.app", None)
    import droidrun.cli.tui

    assert "droidrun.cli.tui.app" not in sys.modules
    assert "droidrun.agent" not in sys.modules
    assert callable(droidrun.cli.tui.run_tui)


def test_default_cli_dispatcher_does_not_load_legacy_main(monkeypatch, capsys) -> None:
    from droidrun.cli import entrypoint

    monkeypatch.setattr(sys, "argv", ["droidrun", "--help"])
    entrypoint.cli()

    output = capsys.readouterr().out
    assert "droidrun serve" in output
    assert "droidrun control" in output
    assert "droidrun legacy" in output
    assert "droidrun.cli.main" not in sys.modules


def test_serve_command_starts_control_plane_without_legacy(monkeypatch) -> None:
    from droidrun.cli import entrypoint
    import droidrun.cli.tui as tui_module

    started = []
    monkeypatch.setattr(tui_module, "run_tui", lambda: started.append(True))
    monkeypatch.setattr(sys, "argv", ["droidrun", "serve"])
    entrypoint.cli()

    assert started == [True]
    assert "droidrun.cli.main" not in sys.modules


def test_legacy_agent_dependencies_are_optional() -> None:
    project_root = Path(__file__).resolve().parents[1]
    with (project_root / "pyproject.toml").open("rb") as source:
        project = tomllib.load(source)["project"]

    core = " ".join(project["dependencies"]).lower()
    assert "llama-index" not in core
    assert "async_adbutils" not in core
    assert "mcp" not in core
    assert "websockets" not in core
    assert {"click", "cryptography", "rich", "textual"} <= {
        value.split(">=", 1)[0].split("==", 1)[0] for value in project["dependencies"]
    }
    legacy = " ".join(project["optional-dependencies"]["legacy"]).lower()
    assert "llama-index==0.14.4" in legacy
    assert "async_adbutils" in legacy
    assert "mcp>=1.26.0" in legacy


def test_activity_monitor_is_available_without_legacy_imports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sys.modules.pop("droidrun.activity_monitor", None)
    monkeypatch.setenv("DROIDRUN_PORTAL_MONITOR_PORT", "8766")

    from droidrun.activity_monitor import PortalActivityMonitor

    assert (
        PortalActivityMonitor.from_config(
            config_path=str(tmp_path / "missing.yaml"),
            mode="control_plane",
        )
        is None
    )
    assert "droidrun.tools.driver.android" not in sys.modules
    assert "droidrun.cli.main" not in sys.modules


def test_control_plane_config_is_loaded_from_project_root() -> None:
    from droidrun.config_paths import control_root, default_config_path
    from droidrun.control_plane.configuration import (
        default_user_config_path as control_plane_config_path,
    )
    from droidrun.monitor_config import (
        default_user_config_path as monitor_config_path,
    )

    project_root = Path(__file__).resolve().parents[1]
    expected = project_root / "config.yaml"
    assert control_root() == project_root
    assert default_config_path() == expected
    assert control_plane_config_path() == expected
    assert monitor_config_path() == expected


def test_default_control_plane_monitor_observes_cross_process_activity(
    service: ControlPlaneService,
) -> None:
    from droidrun.activity_monitor import PortalActivityMonitor
    from droidrun.control_plane.activity_monitor import ControlPlaneActivityFeed

    monitor = PortalActivityMonitor()
    feed = ControlPlaneActivityFeed(service, monitor, poll_interval=60)
    feed.prime()
    assert monitor.events[0].summary == "默认控制面监控已启动"

    writer = ControlPlaneService(
        ControlPlaneStore(service.store.path),
        service.signing_key,
        service.publisher,
    )
    published(writer)
    feed.poll_once()

    release_event = next(event for event in monitor.events if event.kind == "release")
    assert release_event.direction == "control_to_portal"
    assert release_event.data["bundle_id"] == "coins-v3-m4"
    assert release_event.data["signature"]
    assert release_event.data["payload_sha256"]

    failed_report = report(
        8,
        ReportStatus.FAILED,
        latency=500,
        retry=2,
        frame="frame-failed",
    )
    writer.ingest_reports([failed_report])
    feed.poll_once()

    report_event = next(
        event for event in monitor.events if event.kind == "action_result"
    )
    assert report_event.direction == "portal_to_control"
    assert report_event.level == "error"
    assert report_event.data["event_id"] == "event-8"
    assert report_event.data["status"] == "failed"
    assert report_event.data["retry_count"] == 2
    batch_event = next(event for event in monitor.events if event.kind == "result_batch")
    assert batch_event.data["inserted"] == 1
    assert batch_event.data["event_ids"] == ["event-8"]
    snapshot = monitor.snapshot()
    assert snapshot["state"]["mode"] == "control_plane"
    assert snapshot["state"]["release_count"] == 1
    assert snapshot["state"]["result_count"] == 1
    assert snapshot["state"]["exception_count"] == 1


def test_control_plane_monitor_config_enables_dashboard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from droidrun.activity_monitor import PortalActivityMonitor

    monkeypatch.setenv("DROIDRUN_PORTAL_MONITOR_PORT", "not-an-integer")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        "monitor:\n"
        "  host: 127.0.0.1\n"
        "  port: 0\n"
        "  open: false\n",
        encoding="utf-8",
    )

    monitor = PortalActivityMonitor.from_config(
        config_path=str(config_path),
        mode="control_plane",
    )
    assert monitor is not None
    try:
        assert monitor.url.startswith("http://127.0.0.1:")
        state = monitor.snapshot()["state"]
        assert state["mode"] == "control_plane"
        assert state["control_plane_running"] is True
    finally:
        monitor.stop()


def test_real_training_artifact_import_and_missing_model_sync(service: ControlPlaneService) -> None:
    workspace_root = Path(__file__).resolve().parents[2]
    artifact_root = workspace_root / "artifacts" / "models"

    imported = service.import_training_artifacts(artifact_root)

    assert imported
    missing = service.sync_model_bundles(416, 896, [])
    assert len(missing["bundles"]) == 1
    assert missing["bundles"][0]["bundleId"]

    installed = service.sync_model_bundles(
        416,
        896,
        [
            {
                "appId": item["app_id"],
                "modelId": item["model_id"],
                "version": item["version"],
                "engine": "onnxruntime",
            }
            for item in imported
        ],
    )
    assert installed == {"bundles": []}


def _write_training_artifact(
    root: Path,
    *,
    app_id: str,
    version: str,
    onnx: bytes,
    model_id: str | None = None,
    bucket_id: str = "portrait_416x896",
    aspect_min: float = 0.455,
    aspect_max: float = 0.473,
) -> Path:
    import hashlib
    import zipfile

    model_id = model_id or f"{app_id}__{bucket_id}"
    artifact_dir = root / f"{app_id}-{version}-{hashlib.sha256(onnx).hexdigest()[:6]}"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    onnx_sha = hashlib.sha256(onnx).hexdigest()
    manifest = {
        "schemaVersion": 1,
        "modelId": model_id,
        "version": version,
        "engine": "onnxruntime",
        "input": {"width": 416, "height": 896},
        "aspectBucket": {
            "id": bucket_id,
            "width": 416,
            "height": 896,
            "aspectMin": aspect_min,
            "aspectMax": aspect_max,
        },
        "app": {"id": app_id},
        "files": {"models/model.onnx": {"sha256": onnx_sha}},
    }
    manifest_path = artifact_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    zip_path = artifact_dir / "model-package.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("manifest.json", manifest_path.read_bytes())
        archive.writestr("models/model.onnx", onnx)
    zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    report = {
        "schema_version": 1,
        "model_id": model_id,
        "model_version": version,
        "app": {"id": app_id},
        "export": {"format": "onnx", "package_sha256": zip_sha, "onnx_sha256": onnx_sha},
    }
    (artifact_dir / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return artifact_dir


def test_import_groups_latest_versions_per_app_and_reuses_current_bundle(
    service: ControlPlaneService, tmp_path: Path
) -> None:
    root = tmp_path / "artifacts"
    _write_training_artifact(root, app_id="app-a", version="1.9.0", onnx=b"a-1.9.0")
    _write_training_artifact(root, app_id="app-b", version="2.0.0", onnx=b"b-2.0.0")
    _write_training_artifact(root, app_id="app-a", version="1.10.0", onnx=b"a-1.10.0")

    imported = service.import_training_artifacts(root)
    assert len(imported) == 3
    bundle = service.store.get_current_model_bundle("portrait_416x896")
    assert [entry["app_id"] for entry in bundle["models"]] == ["app-a", "app-b"]
    assert bundle["models"][0]["version"] == "1.10.0"  # integer, not string, comparison
    first_bundle_id = bundle["bundle_id"]
    bundle_count = len(service.store.list_model_bundles())

    service.import_training_artifacts(root)
    assert len(service.store.list_model_bundles()) == bundle_count
    assert service.store.get_current_model_bundle("portrait_416x896")["bundle_id"] == first_bundle_id

    _write_training_artifact(root, app_id="app-a", version="1.9.5", onnx=b"a-1.9.5")
    service.import_training_artifacts(root)
    assert len(service.store.list_model_bundles()) == bundle_count

    _write_training_artifact(root, app_id="app-a", version="1.11.0", onnx=b"a-1.11.0")
    service.import_training_artifacts(root)
    current = service.store.get_current_model_bundle("portrait_416x896")
    assert current["models"][0]["version"] == "1.11.0"
    assert current["bundle_id"] != first_bundle_id
    assert len(service.store.list_model_bundles()) == bundle_count + 1


def test_conflicting_artifact_does_not_abort_valid_imports(
    service: ControlPlaneService, tmp_path: Path
) -> None:
    root = tmp_path / "artifacts"
    _write_training_artifact(root, app_id="app-a", version="1.0.0", onnx=b"original")
    service.import_training_artifacts(root)
    conflict_root = root / "00-conflict"
    conflict_root.mkdir()
    _write_training_artifact(conflict_root, app_id="app-a", version="1.0.0", onnx=b"different")
    _write_training_artifact(root, app_id="app-c", version="1.0.0", onnx=b"valid-new-app")

    imported = service.import_training_artifacts(root)

    assert any(item["app_id"] == "app-c" for item in imported)
    artifacts = service.store.list_model_artifacts("portrait_416x896")
    assert any(item["app_id"] == "app-c" for item in artifacts)
    current = service.store.get_current_model_bundle("portrait_416x896")
    assert [entry["app_id"] for entry in current["models"]] == ["app-a", "app-c"]


def test_import_rejects_unsafe_identifiers_without_writing_outside_root(
    service: ControlPlaneService, tmp_path: Path
) -> None:
    root = tmp_path / "artifacts"
    _write_training_artifact(
        root,
        app_id="app-a",
        version="../../escape",
        onnx=b"bad",
        model_id="../../escape",
    )

    assert service.import_training_artifacts(root) == []
    assert not (tmp_path / "escape").exists()


def test_ambiguous_aspect_bucket_match_is_unavailable(service: ControlPlaneService) -> None:
    from droidrun.control_plane.models import AspectBucket

    for bucket_id, low, high in (("a_bucket", 455000, 500000), ("b_bucket", 460000, 473000)):
        service.register_model_artifact(
            {
                "app_id": "app-a",
                "aspect_bucket": bucket_id,
                "model_id": f"app-a__{bucket_id}",
                "version": "1.0.0",
                "runtime": "onnxruntime",
                "uri": f"https://packages.example.test/{bucket_id}.zip",
                "sha256": "b" * 64,
                "size_bytes": 10,
                "input_width": 416,
                "input_height": 896,
                "package_format": "vision-zip-v1",
                "compatibility": {
                    "platforms": ["android"],
                    "aspect_ratio_min_ppm": low,
                    "aspect_ratio_max_ppm": high,
                },
            }
        )
        service.rebuild_model_bundle(AspectBucket(bucket_id, 416, 896, low, high))

    with pytest.raises(SyncUnavailableError):
        service.sync_model_bundles(416, 896, [])


def test_bundle_model_cannot_disagree_with_bucket_definition() -> None:
    from droidrun.control_plane.models import AspectBucket, ModelBundle, ModelBundleEntry

    entry = ModelBundleEntry(
        app_id="app-a",
        model_id="app-a__portrait_416x896",
        version="1.0.0",
        runtime="onnxruntime",
        uri="https://packages.example.test/a.zip",
        sha256="c" * 64,
        size_bytes=10,
        input_width=416,
        input_height=896,
        package_format="vision-zip-v1",
        compatibility=ModelCompatibility(("android",), 460000, 473000),
    )
    with pytest.raises(ValueError):
        ModelBundle(
            schema_version=1,
            bundle_type="model_bundle",
            bundle_id="bundle-a",
            aspect_bucket=AspectBucket("portrait_416x896", 416, 896, 455000, 473000),
            created_at=utc_now(),
            models=(entry,),
        )
