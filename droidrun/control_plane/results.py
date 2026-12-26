"""Result ingestion and workflow-level metrics."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Iterable, Mapping

from droidrun.control_plane.models import ActionResultReport, ReportStatus


def percentile(values: Iterable[int | float], percent: float) -> float | None:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percent / 100
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction, 2)


def aggregate_metrics(reports: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(reports)
    terminal = [row for row in rows if ReportStatus(row["status"]).is_terminal]
    terminal_count = len(terminal)
    successes = sum(row["status"] == ReportStatus.SUCCESS.value for row in terminal)
    status_counts = Counter(row["status"] for row in rows)
    latencies = [row["latency_ms"] for row in terminal]
    retries = sum(int(row.get("retry_count", 0)) > 0 for row in terminal)
    takeovers = sum(bool(row.get("manual_takeover")) for row in terminal)
    sessions = {(row["session_id"], row["bundle_id"]) for row in rows}

    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in terminal:
        grouped[(row["workflow_id"], row["bundle_id"], row["device_id"])].append(row)
    groups = []
    for (workflow_id, bundle_id, device_id), values in sorted(grouped.items()):
        group_successes = sum(row["status"] == ReportStatus.SUCCESS.value for row in values)
        groups.append(
            {
                "workflow_id": workflow_id,
                "bundle_id": bundle_id,
                "device_id": device_id,
                "steps": len(values),
                "success_rate": round(group_successes / len(values), 4) if values else 0,
                "p95_latency_ms": percentile(
                    (row["latency_ms"] for row in values), 95
                ),
            }
        )

    return {
        "reports": len(rows),
        "terminal_steps": terminal_count,
        "sessions": len(sessions),
        "successes": successes,
        "success_rate": round(successes / terminal_count, 4) if terminal_count else None,
        "retry_rate": round(retries / terminal_count, 4) if terminal_count else None,
        "manual_takeover_rate": (
            round(takeovers / terminal_count, 4) if terminal_count else None
        ),
        "latency_ms": {
            "p50": percentile(latencies, 50),
            "p95": percentile(latencies, 95),
            "p99": percentile(latencies, 99),
        },
        "status_counts": dict(sorted(status_counts.items())),
        "groups": groups,
    }


def latest_reports(reports: Iterable[Mapping[str, Any]], limit: int = 100) -> list[dict[str, Any]]:
    ordered = sorted(reports, key=lambda row: row["occurred_at"], reverse=True)
    return [dict(row) for row in ordered[:limit]]
