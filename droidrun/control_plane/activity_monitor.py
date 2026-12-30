"""Incremental activity projection for the default backend control plane."""

from __future__ import annotations

import logging
import threading
from typing import Any, Mapping

from droidrun.activity_monitor import PortalActivityMonitor
from droidrun.control_plane.service import ControlPlaneService

logger = logging.getLogger("droidrun")


class ControlPlaneActivityFeed:
    """Project persisted control-plane activity into the browser monitor.

    Operator commands are normally separate short-lived processes. Reading the
    shared SQLite state makes their releases, ingested reports and lifecycle
    changes visible to the long-running TUI process without exposing a second
    write API on the monitor's HTTP server.
    """

    def __init__(
        self,
        service: ControlPlaneService,
        monitor: PortalActivityMonitor,
        *,
        poll_interval: float = 0.4,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be positive")
        self.service = service
        self.monitor = monitor
        self.poll_interval = poll_interval
        self._last_audit_id = 0
        self._seen_results: set[str] = set()
        self._primed = False
        self._last_poll_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Record the initial state and poll for changes in a daemon thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        try:
            self.prime()
        except Exception as error:
            self._report_error(error)
        self._thread = threading.Thread(
            target=self._run,
            name="droidrun-control-plane-monitor",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)
        if self._primed:
            self.monitor.update_state(control_plane_running=False)

    def prime(self) -> None:
        """Set a baseline so existing history is not replayed as new activity."""
        audit = self.service.store.list_audit(limit=1)
        self._last_audit_id = audit[0]["id"] if audit else 0
        self._seen_results = {
            report["event_id"]
            for report in self.service.store.list_results(limit=10_000)
        }
        snapshot = self.service.dashboard_snapshot()
        self._update_state(snapshot)
        self.monitor.record(
            direction="system",
            kind="control_plane",
            summary="默认控制面监控已启动",
            data={
                "mode": "signed_https_packages",
                "workflow_count": len(snapshot["workflows"]),
                "model_count": len(snapshot["models"]),
                "release_count": len(snapshot["releases"]),
                "result_count": snapshot["metrics"]["reports"],
                "exception_count": len(snapshot["exceptions"]),
                "signing_key_id": snapshot["signing_key_id"],
                "package_base_url": snapshot["package_base_url"],
                "database_path": snapshot["database_path"],
            },
        )
        self._primed = True

    def poll_once(self) -> None:
        """Synchronize one incremental batch; also useful for deterministic tests."""
        try:
            if not self._primed:
                self.prime()
                return
            snapshot = self.service.dashboard_snapshot()
            audit = self.service.store.list_audit_after(self._last_audit_id)
            for item in audit:
                self._record_audit(item)
                self._last_audit_id = item["id"]
            results = sorted(
                self.service.store.list_results(limit=10_000),
                key=lambda row: row["occurred_at"],
            )
            for report in results:
                event_id = report["event_id"]
                if event_id in self._seen_results:
                    continue
                self._record_report(report)
                self._seen_results.add(event_id)
            self._update_state(snapshot)
            self._last_poll_error = None
        except Exception as error:
            self._report_error(error)

    def _run(self) -> None:
        while not self._stop.wait(self.poll_interval):
            self.poll_once()

    def _update_state(self, snapshot: Mapping[str, Any]) -> None:
        self.monitor.update_state(
            mode="control_plane",
            control_plane_running=True,
            workflow_count=len(snapshot["workflows"]),
            model_count=len(snapshot["models"]),
            release_count=len(snapshot["releases"]),
            result_count=snapshot["metrics"]["reports"],
            exception_count=len(snapshot["exceptions"]),
            signing_key_id=snapshot["signing_key_id"],
            package_base_url=snapshot["package_base_url"],
            database_path=snapshot["database_path"],
        )

    def _record_audit(self, item: Mapping[str, Any]) -> None:
        event_type = str(item["event_type"])
        subject_id = str(item["subject_id"])
        payload = item["payload"]
        actor = str(item["actor"])
        data: Any = {"event": dict(item)}

        if event_type == "workflow.registered":
            workflow_id, _, version = subject_id.rpartition("@")
            document = self.service.store.get_workflow(workflow_id, version)
            data = document if document is not None else data
            self._record("system", "catalog", f"工作流已注册：{subject_id}", data)
            return
        if event_type == "model.registered":
            model_id, _, version = subject_id.rpartition("@")
            document = self.service.store.get_release_model(model_id, version)
            data = document if document is not None else data
            self._record("system", "catalog", f"模型已注册：{subject_id}", data)
            return
        if event_type == "release.published":
            document = self.service.store.get_release(subject_id)
            data = document if document is not None else data
            self._record(
                "control_to_portal",
                "release",
                f"签名发布包已写入发布目录：{subject_id}",
                data,
            )
            return
        if event_type in {"release.deprecated", "release.revoked"}:
            status = event_type.removeprefix("release.")
            data = payload.get("document", data) if isinstance(payload, Mapping) else data
            self._record(
                "control_to_portal",
                "release_status",
                f"发布包状态变更为 {status}：{subject_id}",
                data,
                level="warning",
            )
            return
        if event_type == "results.ingested":
            self._record(
                "system",
                "result_batch",
                (
                    f"动作结果批次：接收 {payload.get('received', 0)}，"
                    f"新增 {payload.get('inserted', 0)}，重复 {payload.get('duplicates', 0)}"
                ),
                {"actor": actor, **dict(payload)},
            )
            return
        if event_type == "exception.opened":
            self._record(
                "system",
                "exception",
                f"异常已进入队列：{subject_id}",
                {"actor": actor, **dict(payload)},
                level="warning",
            )
            return
        if event_type == "exception.updated":
            level = "warning" if payload.get("status") == "needs_review" else "info"
            self._record(
                "system",
                "exception",
                f"异常状态已更新：{subject_id} → {payload.get('status', 'unknown')}",
                {"actor": actor, **dict(payload)},
                level=level,
            )
            return
        self._record("system", "audit", event_type, data)

    def _record_report(self, report: Mapping[str, Any]) -> None:
        status = str(report.get("status", "unknown"))
        target = report.get("target_id") or "-"
        workflow = f"{report.get('workflow_id', '-')}@{report.get('workflow_version', '-')}"
        level = "info"
        if status in {"failed", "recognition_failure"}:
            level = "error"
        elif status in {
            "unexpected_dialog",
            "wrong_page",
            "ambiguous",
            "unknown_page",
        }:
            level = "warning"
        self._record(
            "portal_to_control",
            "action_result",
            f"{status}：{workflow} / {target}（设备 {report.get('device_id', '-')}）",
            report,
            level=level,
        )

    def _record(
        self,
        direction: str,
        kind: str,
        summary: str,
        data: Any,
        *,
        level: str = "info",
    ) -> None:
        self.monitor.record(
            direction=direction,
            kind=kind,
            summary=summary,
            data=data,
            level=level,
        )

    def _report_error(self, error: Exception) -> None:
        message = f"读取控制面活动失败：{error}"
        logger.exception(message)
        if message == self._last_poll_error:
            return
        self._last_poll_error = message
        self.monitor.record(
            direction="system",
            kind="error",
            summary=message,
            data={"error": str(error), "type": type(error).__name__},
            level="error",
        )
