"""Operational TUI for the deterministic backend control plane."""

from __future__ import annotations

import json
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import DataTable, Footer, Header, Static, TabbedContent, TabPane

from droidrun.control_plane.service import ControlPlaneService, create_default_service


def _percent(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.1f}%"


def _number(value: int | float | None, suffix: str = "") -> str:
    return "—" if value is None else f"{value:g}{suffix}"


def _model_table_rows(models: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            item["model_id"],
            item["version"],
            item["app_id"],
            item["aspect_bucket"],
            item["runtime"],
            item["sha256"][:12] + "…",
            item["uri"],
        )
        for item in models
    ]


class ControlPlaneTUI(App):
    """Read-oriented backend console; it never starts an LLM Agent or device driver."""

    TITLE = "Droidrun Control Plane"
    SUB_TITLE = "签名发布 · 结果汇总 · 指标审计 · 受控异常"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("r", "refresh", "刷新"),
        Binding("q", "quit", "退出"),
    ]
    CSS = """
    Screen { background: #11131a; color: #cad3f6; }
    #summary {
        height: 4;
        padding: 1 2;
        background: #181b25;
        color: #cad3f6;
        border-bottom: solid #363a4f;
    }
    TabbedContent { height: 1fr; }
    TabPane { padding: 1 2; }
    .section-title { color: #b7bdf8; text-style: bold; margin-bottom: 1; }
    .note { color: #838bbc; margin-bottom: 1; }
    DataTable { height: 1fr; background: #181b25; }
    #overview-text, #metrics-text, #exception-guide {
        height: auto;
        margin-bottom: 1;
        color: #cad3f6;
    }
    #catalog-tables { height: 1fr; }
    """

    def __init__(self, service: ControlPlaneService | None = None) -> None:
        super().__init__()
        self.service = service or create_default_service()

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("正在加载控制面状态…", id="summary")
        with TabbedContent(initial="overview"):
            with TabPane("概览", id="overview"):
                yield Static(id="overview-text")
                yield Static("最近动作结果", classes="section-title")
                yield DataTable(id="recent-results")
            with TabPane("发布中心", id="releases"):
                yield Static(
                    "只展示已签名、可经短 HTTPS 下载的不可变工作流/模型包；撤销和弃用必须留审计记录。",
                    classes="note",
                )
                yield DataTable(id="releases-table")
            with TabPane("工作流与模型", id="catalog"):
                with Vertical(id="catalog-tables"):
                    yield Static("工作流定义", classes="section-title")
                    yield DataTable(id="workflows-table")
                    yield Static("模型制品", classes="section-title")
                    yield DataTable(id="models-table")
            with TabPane("指标审计", id="metrics"):
                yield Static(id="metrics-text")
                yield Static("分组指标", classes="section-title")
                yield DataTable(id="groups-table")
                yield Static("操作审计", classes="section-title")
                yield DataTable(id="audit-table")
            with TabPane("异常队列", id="exceptions"):
                yield Static(
                    "只有 ambiguous、unknown_page、recognition_failure，或达到重试阈值的 "
                    "failed/wrong_page 才进入队列。LLM 只能提出短期动作，仍需通过动作白名单、"
                    "frameId、版本、坐标、有效期和置信度校验；高风险目标必须人工复核。",
                    id="exception-guide",
                )
                yield DataTable(id="exceptions-table")
        yield Footer()

    def on_mount(self) -> None:
        tables = {
            "recent": (
                "recent-results",
                ("时间", "设备", "工作流", "步骤", "状态", "延迟", "重试"),
            ),
            "releases": (
                "releases-table",
                ("Bundle", "工作流", "模型", "通道", "灰度", "状态", "签名"),
            ),
            "workflows": (
                "workflows-table",
                ("工作流", "版本", "App", "兼容版本", "入口状态", "目标数", "动作白名单"),
            ),
            "models": (
                "models-table",
                ("模型", "版本", "App", "比例桶", "运行时", "SHA-256", "制品"),
            ),
            "groups": (
                "groups-table",
                ("工作流", "Bundle", "设备", "步骤", "成功率", "P95 延迟"),
            ),
            "audit": ("audit-table", ("时间", "事件", "操作者", "对象", "摘要")),
            "exceptions": (
                "exceptions-table",
                ("Case", "时间", "设备", "Bundle", "原因", "状态", "重试", "处理结果"),
            ),
        }
        for _, (widget_id, columns) in tables.items():
            self.query_one(f"#{widget_id}", DataTable).add_columns(*columns)
        self._refresh()

    def action_refresh(self) -> None:
        self._refresh()

    def _refresh(self) -> None:
        try:
            snapshot = self.service.dashboard_snapshot()
        except Exception as error:
            self.query_one("#summary", Static).update(f"控制面数据读取失败：{error}")
            return
        self._render_summary(snapshot)
        self._render_overview(snapshot)
        self._render_releases(snapshot["releases"])
        self._render_catalog(snapshot["workflows"], snapshot["models"])
        self._render_metrics(snapshot)
        self._render_exceptions(snapshot["exceptions"])

    @staticmethod
    def _replace_rows(table: DataTable, rows: list[tuple[Any, ...]]) -> None:
        table.clear()
        for row in rows:
            table.add_row(*row)

    def _render_summary(self, snapshot: dict[str, Any]) -> None:
        metrics = snapshot["metrics"]
        open_exceptions = sum(
            item["status"] != "resolved" for item in snapshot["exceptions"]
        )
        published = sum(item["status"] == "published" for item in snapshot["releases"])
        text = (
            f"[b]后端控制面[/b]  发布包 {published}/{len(snapshot['releases'])}  "
            f"会话 {metrics['sessions']}  终态步骤 {metrics['terminal_steps']}  "
            f"成功率 {_percent(metrics['success_rate'])}  "
            f"P95 {_number(metrics['latency_ms']['p95'], ' ms')}  "
            f"待处理异常 {open_exceptions}\n"
            f"签名密钥 {snapshot['signing_key_id']}  "
            f"发布源 {snapshot['package_base_url']}"
        )
        self.query_one("#summary", Static).update(text)

    def _render_overview(self, snapshot: dict[str, Any]) -> None:
        metrics = snapshot["metrics"]
        channels: dict[str, int] = {}
        for release in snapshot["releases"]:
            channels[release["channel"]] = channels.get(release["channel"], 0) + 1
        channel_text = "  ".join(f"{name}={count}" for name, count in sorted(channels.items()))
        text = (
            f"工作流定义 {len(snapshot['workflows'])}    模型制品 {len(snapshot['models'])}    "
            f"发布通道 {channel_text or '—'}\n"
            f"动作结果 {metrics['reports']}    会话 {metrics['sessions']}    "
            f"重试率 {_percent(metrics['retry_rate'])}    "
            f"人工接管率 {_percent(metrics['manual_takeover_rate'])}\n"
            f"状态分布 {json.dumps(metrics['status_counts'], ensure_ascii=False)}"
        )
        self.query_one("#overview-text", Static).update(text)
        rows = [
            (
                item["occurred_at"].replace("T", " ")[:19],
                item["device_id"],
                f"{item['workflow_id']}@{item['workflow_version']}",
                item["step_index"],
                item["status"],
                f"{item['latency_ms']} ms",
                item.get("retry_count", 0),
            )
            for item in snapshot["recent_reports"][:100]
        ]
        self._replace_rows(self.query_one("#recent-results", DataTable), rows)

    def _render_releases(self, releases: list[dict[str, Any]]) -> None:
        rows = []
        for item in releases:
            models = ", ".join(
                f"{model['model_id']}@{model['version']}" for model in item["models"]
            )
            signature = (
                "已签名" if self.service.verify_release(item["bundle_id"]) else "签名异常"
            )
            rows.append(
                (
                    item["bundle_id"],
                    f"{item['workflow']['workflow_id']}@{item['workflow']['version']}",
                    models,
                    item["channel"],
                    f"{item['rollout_percent']}%",
                    item["status"],
                    signature,
                )
            )
        self._replace_rows(self.query_one("#releases-table", DataTable), rows)

    def _render_catalog(
        self,
        workflows: list[dict[str, Any]],
        models: list[dict[str, Any]],
    ) -> None:
        workflow_rows = [
            (
                item["workflow_id"],
                item["version"],
                item["app_id"],
                ", ".join(item["app_versions"]),
                item["entry_state"],
                len(item["targets"]),
                ", ".join(item["allowed_actions"]),
            )
            for item in workflows
        ]
        model_rows = _model_table_rows(models)
        self._replace_rows(self.query_one("#workflows-table", DataTable), workflow_rows)
        self._replace_rows(self.query_one("#models-table", DataTable), model_rows)

    def _render_metrics(self, snapshot: dict[str, Any]) -> None:
        metrics = snapshot["metrics"]
        latency = metrics["latency_ms"]
        text = (
            f"成功率 {_percent(metrics['success_rate'])}    "
            f"重试率 {_percent(metrics['retry_rate'])}    "
            f"人工接管率 {_percent(metrics['manual_takeover_rate'])}\n"
            f"P50 {_number(latency['p50'], ' ms')}    "
            f"P95 {_number(latency['p95'], ' ms')}    "
            f"P99 {_number(latency['p99'], ' ms')}\n"
            f"状态分布 {json.dumps(metrics['status_counts'], ensure_ascii=False)}"
        )
        self.query_one("#metrics-text", Static).update(text)
        group_rows = [
            (
                item["workflow_id"],
                item["bundle_id"],
                item["device_id"],
                item["steps"],
                _percent(item["success_rate"]),
                _number(item["p95_latency_ms"], " ms"),
            )
            for item in metrics["groups"]
        ]
        self._replace_rows(self.query_one("#groups-table", DataTable), group_rows)
        audit_rows = [
            (
                item["occurred_at"].replace("T", " ")[:19],
                item["event_type"],
                item["actor"],
                f"{item['subject_type']}:{item['subject_id']}",
                json.dumps(item["payload"], ensure_ascii=False, sort_keys=True),
            )
            for item in snapshot["audit"][:100]
        ]
        self._replace_rows(self.query_one("#audit-table", DataTable), audit_rows)

    def _render_exceptions(self, exceptions: list[dict[str, Any]]) -> None:
        rows = [
            (
                item["case_id"],
                item["created_at"].replace("T", " ")[:19],
                item["device_id"],
                item["bundle_id"],
                item["reason"],
                item["status"],
                item["retry_count"],
                item.get("resolution") or "—",
            )
            for item in exceptions
        ]
        self._replace_rows(self.query_one("#exceptions-table", DataTable), rows)
