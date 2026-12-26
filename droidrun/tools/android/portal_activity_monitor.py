"""Compatibility entry point for the retained Portal reverse monitor."""

from __future__ import annotations

import asyncio
import threading
import webbrowser
from typing import Any

from droidrun.activity_monitor import (  # noqa: F401
    DASHBOARD_HTML,
    DEFAULT_MONITOR_HOST,
    DEFAULT_MONITOR_PORT,
    ActivityEvent,
    ActivityMonitor,
    PortalActivityEvent,
    PortalActivityMonitor,
)


def _parse_cli_args() -> Any:
    import argparse

    parser = argparse.ArgumentParser(
        description="Run a Portal reverse host with the local activity monitor window."
    )
    parser.add_argument(
        "--listen-url",
        default="ws://0.0.0.0:8765/reverse",
        help="Portal reverse WebSocket listen URL",
    )
    parser.add_argument("--monitor-host", default=DEFAULT_MONITOR_HOST)
    parser.add_argument("--monitor-port", type=int, default=DEFAULT_MONITOR_PORT)
    parser.add_argument("--catalog", default=None, help="Optional vision model catalog JSON")
    parser.add_argument("--resolution-state", default=None, help="Device resolution state file")
    parser.add_argument("--open", action="store_true", help="Open the monitor in the browser")
    return parser.parse_args()


async def _run_monitor_standalone() -> None:
    from droidrun.tools.android.device_resolution_store import JsonDeviceResolutionStore
    from droidrun.tools.android.reverse_portal_client import ReversePortalClient
    from droidrun.tools.android.vision_model_distribution import VisionModelCatalog

    args = _parse_cli_args()
    monitor = PortalActivityMonitor(host=args.monitor_host, port=args.monitor_port)
    monitor.start()
    catalog = VisionModelCatalog.from_file(args.catalog) if args.catalog else None
    client = ReversePortalClient(
        listen_url=args.listen_url,
        vision_model_catalog=catalog,
        device_resolution_store=JsonDeviceResolutionStore(args.resolution_state),
        activity_monitor=monitor,
    )
    print(f"Portal 控制端监听：{client.listen_url}")
    print(f"实时监控窗口：{monitor.url}")
    if args.open:
        threading.Timer(0.3, webbrowser.open, args=(monitor.url,)).start()
    try:
        await client.connect()
        await asyncio.Future()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        monitor.stop()


if __name__ == "__main__":
    asyncio.run(_run_monitor_standalone())
