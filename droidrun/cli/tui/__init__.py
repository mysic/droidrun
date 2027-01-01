"""Droidrun backend control-plane terminal interface."""

import logging

logger = logging.getLogger("droidrun")


def run_tui():
    """Run the backend control plane without starting legacy Agent workflows."""
    from droidrun.cli.tui.control_plane_app import ControlPlaneTUI
    from droidrun.control_plane.activity_monitor import ControlPlaneActivityFeed
    from droidrun.control_plane.package_server import PackageFileServer
    from droidrun.control_plane.service import create_default_service
    from droidrun.control_plane.sync_sections import build_portal_sync_dispatcher

    monitor = None
    feed = None
    package_server = None
    service = create_default_service()
    if service.training_artifacts_root is not None:
        service.import_training_artifacts(service.training_artifacts_root)
    try:
        package_server = PackageFileServer.from_public_url(
            service.publisher.root,
            service.publisher.public_base_url,
        )
        if package_server is not None:

            def sync_callback(
                width: int, height: int, models: list[dict[str, object]]
            ) -> dict[str, object]:
                if service.training_artifacts_root is not None:
                    service.import_training_artifacts(service.training_artifacts_root)
                return service.sync_model_bundles(width, height, models)

            package_server.sync_callback = sync_callback
            package_server.sync_dispatcher = build_portal_sync_dispatcher(
                service,
                before_models=lambda: (
                    service.import_training_artifacts(service.training_artifacts_root)
                    if service.training_artifacts_root is not None
                    else None
                ),
            )
            package_server.sync_authorizer = service.authenticate_device_sync_token
            package_server.enroll_callback = lambda device_id: service.enroll_device_sync_token(
                device_id,
                actor="portal-enrollment",
            )
        if package_server is not None:
            try:
                package_server.start()
            except OSError:
                logger.exception(
                    "Unable to start package file server at %s",
                    package_server.url,
                )
                package_server = None
        from droidrun.activity_monitor import PortalActivityMonitor

        monitor = PortalActivityMonitor.from_config(mode="control_plane")
        if monitor is not None:
            feed = ControlPlaneActivityFeed(service, monitor)
            feed.start()
        app = ControlPlaneTUI(service=service)
        app.run()
    finally:
        if package_server is not None:
            package_server.stop()
        if feed is not None:
            feed.stop()
        if monitor is not None:
            monitor.stop()


__all__ = ["ControlPlaneTUI", "run_tui"]


def __getattr__(name: str):
    # The legacy chat TUI remains at its original module, but importing this
    # package must not import or start it.
    if name == "DroidTUI":
        from droidrun.cli.tui.app import DroidTUI

        return DroidTUI
    raise AttributeError(name)
