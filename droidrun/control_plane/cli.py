"""Operator commands for registering and publishing control-plane resources."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import click

from droidrun.control_plane.models import ExceptionStatus, ReleaseStatus
from droidrun.control_plane.service import create_default_service


def _load_document(path: str) -> Any:
    try:
        source = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        return json.loads(source)
    except (OSError, json.JSONDecodeError) as error:
        raise click.ClickException(f"cannot read JSON document: {error}") from error


def _load_ndjson(path: str) -> list[dict[str, Any]]:
    try:
        source = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        stripped = source.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            value = json.loads(stripped)
            if not isinstance(value, list):
                raise ValueError("top-level JSON value must be an array")
            return value
        return [json.loads(line) for line in source.splitlines() if line.strip()]
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise click.ClickException(f"cannot read result reports: {error}") from error


def _parse_model_ref(value: str) -> tuple[str, str]:
    model_id, separator, version = value.rpartition("@")
    if not separator or not model_id or not version:
        raise click.BadParameter("model reference must use MODEL_ID@VERSION")
    return model_id, version


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
def cli() -> None:
    """Operate signed releases, result ingestion, metrics and exception review."""


@cli.command("serve")
def serve_command() -> None:
    """Start the backend control-plane terminal dashboard."""
    from droidrun.cli.tui import run_tui

    run_tui()


@cli.command("tui", hidden=True)
def tui_command() -> None:
    """Compatibility alias for serve."""
    serve_command()


@cli.group("workflow")
def workflow_group() -> None:
    """Register immutable workflow definitions."""


@workflow_group.command("register")
@click.argument("json_file")
@click.option("--actor", default="operator", show_default=True)
def workflow_register(json_file: str, actor: str) -> None:
    document = _load_document(json_file)
    try:
        workflow = create_default_service().register_workflow(document, actor=actor)
    except (KeyError, TypeError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(
        f"Registered workflow {workflow.workflow_id}@{workflow.version} for {workflow.app_id}"
    )


@cli.group("workflow-package")
def workflow_package_group() -> None:
    """Publish signed Portal-local workflow packages."""


@workflow_package_group.command("publish")
@click.argument("json_file")
@click.option("--actor", default="operator", show_default=True)
def workflow_package_publish(json_file: str, actor: str) -> None:
    document = _load_document(json_file)
    try:
        published = create_default_service().publish_portal_workflow_package(
            document,
            actor=actor,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    signed = published["document"]
    click.echo(
        json.dumps(
            {
                "bundle_id": signed["bundle_id"],
                "package_url": published["package_url"],
                "payload_sha256": signed["payload_sha256"],
                "key_id": signed["key_id"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


@workflow_package_group.command("select")
@click.argument("bundle_id")
@click.option("--actor", default="operator", show_default=True)
def workflow_package_select(bundle_id: str, actor: str) -> None:
    """Select one published package as the current Portal delivery target."""
    try:
        selected = create_default_service().select_portal_workflow_package(
            bundle_id,
            actor=actor,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    workflow = selected["workflow"]
    click.echo(
        f"Selected workflow package {bundle_id} for {workflow['workflow_id']}@{workflow['version']}"
    )


@cli.group("device-sync")
def device_sync_group() -> None:
    """Revoke per-device synchronization credentials when recovery is required."""


@device_sync_group.command("revoke")
@click.argument("device_id")
@click.option("--actor", default="operator", show_default=True)
def device_sync_revoke(device_id: str, actor: str) -> None:
    """Revoke one Portal device without affecting other devices."""
    try:
        create_default_service().revoke_device_sync_token(device_id, actor=actor)
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"Revoked synchronization credential for {device_id}")


@cli.group("model")
def model_group() -> None:
    """Register immutable model artifact metadata."""


@model_group.command("register")
@click.argument("json_file")
@click.option("--actor", default="operator", show_default=True)
def model_register(json_file: str, actor: str) -> None:
    document = _load_document(json_file)
    try:
        model = create_default_service().register_model(document, actor=actor)
    except (KeyError, TypeError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"Registered model {model.model_id}@{model.version} sha256={model.sha256[:12]}…")


@cli.group("release")
def release_group() -> None:
    """Publish or withdraw signed workflow/model bundles."""


@release_group.command("publish")
@click.option("--workflow", "workflow_ref", required=True, help="WORKFLOW_ID@VERSION")
@click.option("--model", "model_refs", required=True, multiple=True, help="MODEL_ID@VERSION")
@click.option("--channel", default="stable", show_default=True)
@click.option("--rollout", default=100, type=click.IntRange(0, 100), show_default=True)
@click.option("--bundle-id", default=None)
@click.option("--actor", default="operator", show_default=True)
def release_publish(
    workflow_ref: str,
    model_refs: tuple[str, ...],
    channel: str,
    rollout: int,
    bundle_id: str | None,
    actor: str,
) -> None:
    workflow_id, separator, workflow_version = workflow_ref.rpartition("@")
    if not separator or not workflow_id or not workflow_version:
        raise click.BadParameter("workflow reference must use WORKFLOW_ID@VERSION")
    try:
        release = create_default_service().publish_bundle(
            workflow_id,
            workflow_version,
            [_parse_model_ref(value) for value in model_refs],
            channel=channel,
            rollout_percent=rollout,
            actor=actor,
            bundle_id=bundle_id,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(
        json.dumps(
            {
                "bundle_id": release.bundle_id,
                "package_url": release.package_url,
                "payload_sha256": release.payload_sha256,
                "key_id": release.key_id,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _change_release(bundle_id: str, status: ReleaseStatus, actor: str, reason: str) -> None:
    try:
        release = create_default_service().change_release_status(
            bundle_id, status, actor=actor, reason=reason
        )
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"{release['bundle_id']}: {release['status']}")


@release_group.command("deprecate")
@click.argument("bundle_id")
@click.option("--reason", default="")
@click.option("--actor", default="operator", show_default=True)
def release_deprecate(bundle_id: str, reason: str, actor: str) -> None:
    _change_release(bundle_id, ReleaseStatus.DEPRECATED, actor, reason)


@release_group.command("revoke")
@click.argument("bundle_id")
@click.option("--reason", required=True)
@click.option("--actor", default="operator", show_default=True)
def release_revoke(bundle_id: str, reason: str, actor: str) -> None:
    _change_release(bundle_id, ReleaseStatus.REVOKED, actor, reason)


@cli.group("results")
def results_group() -> None:
    """Ingest batched Portal action results."""


@results_group.command("ingest")
@click.argument("reports_file")
def results_ingest(reports_file: str) -> None:
    reports = _load_ndjson(reports_file)
    try:
        summary = create_default_service().ingest_reports(reports)
    except (KeyError, TypeError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(json.dumps(summary.__dict__, ensure_ascii=False, indent=2))


@cli.command("report")
@click.option("--json-output", is_flag=True)
def report_command(json_output: bool) -> None:
    """Show aggregated workflow metrics and open exceptions."""
    snapshot = create_default_service().dashboard_snapshot()
    if json_output:
        click.echo(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return
    metrics = snapshot["metrics"]
    click.echo(
        f"sessions={metrics['sessions']} terminal_steps={metrics['terminal_steps']} "
        f"success_rate={metrics['success_rate']} "
        f"p95_ms={metrics['latency_ms']['p95']}"
    )
    click.echo(
        f"workflows={len(snapshot['workflows'])} models={len(snapshot['models'])} "
        f"releases={len(snapshot['releases'])} "
        f"open_exceptions={sum(item['status'] != 'resolved' for item in snapshot['exceptions'])}"
    )


@cli.group("exception")
def exception_group() -> None:
    """Inspect and resolve controlled fallback cases."""


@exception_group.command("list")
def exception_list() -> None:
    click.echo(
        json.dumps(
            create_default_service().list_exceptions(),
            ensure_ascii=False,
            indent=2,
        )
    )


@exception_group.command("resolve")
@click.argument("case_id")
@click.argument("resolution")
@click.option("--status", type=click.Choice(["resolved", "needs_review"]), default="resolved")
@click.option("--actor", default="operator", show_default=True)
def exception_resolve(case_id: str, resolution: str, status: str, actor: str) -> None:
    try:
        updated = create_default_service().resolve_exception(
            case_id,
            status=ExceptionStatus(status),
            resolution=resolution,
            actor=actor,
        )
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"{updated['case_id']}: {updated['status']} ({updated['resolution']})")
