"""SQLite persistence for the backend control plane."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping

from droidrun.control_plane.models import (
    ExceptionCase,
    ExceptionStatus,
    format_timestamp,
    utc_now,
)


class ConflictError(RuntimeError):
    """Raised when an immutable record exists with different content."""


class ControlPlaneStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (workflow_id, version)
                );
                CREATE TABLE IF NOT EXISTS legacy_workflow_models (
                    model_id TEXT NOT NULL,
                    version TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (model_id, version)
                );
                CREATE TABLE IF NOT EXISTS model_artifacts (
                    app_id TEXT NOT NULL,
                    aspect_bucket TEXT NOT NULL,
                    version TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (app_id, aspect_bucket, version)
                );
                CREATE TABLE IF NOT EXISTS model_bundles (
                    bundle_id TEXT PRIMARY KEY,
                    aspect_bucket TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS model_current_bundles (
                    aspect_bucket TEXT PRIMARY KEY,
                    bundle_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS releases (
                    bundle_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_releases_created
                    ON releases(created_at DESC);
                CREATE TABLE IF NOT EXISTS portal_workflow_packages (
                    bundle_id TEXT PRIMARY KEY,
                    workflow_id TEXT NOT NULL,
                    workflow_version TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    rollout_percent INTEGER NOT NULL,
                    payload_sha256 TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_portal_workflow_packages_created
                    ON portal_workflow_packages(created_at DESC);
                CREATE TABLE IF NOT EXISTS portal_workflow_current (
                    workflow_id TEXT PRIMARY KEY,
                    bundle_id TEXT NOT NULL UNIQUE,
                    selected_at TEXT NOT NULL,
                    FOREIGN KEY(bundle_id)
                        REFERENCES portal_workflow_packages(bundle_id)
                );
                CREATE TABLE IF NOT EXISTS device_sync_credentials (
                    device_id TEXT PRIMARY KEY,
                    token_sha256 TEXT NOT NULL,
                    issued_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS results (
                    event_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    bundle_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_results_occurred
                    ON results(occurred_at DESC);
                CREATE TABLE IF NOT EXISTS exceptions (
                    case_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_exceptions_status
                    ON exceptions(status, updated_at DESC);
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    subject_type TEXT NOT NULL,
                    subject_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_audit_occurred
                    ON audit(occurred_at DESC);
                """
            )
            self._migrate_legacy_workflow_models(connection)

    @staticmethod
    def _migrate_legacy_workflow_models(connection: sqlite3.Connection) -> None:
        """Move old workflow-release models out of the generic catalog table."""
        tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        if "models" not in tables:
            return

        for row in connection.execute(
            "SELECT model_id, version, payload, created_at FROM models"
        ).fetchall():
            existing = connection.execute(
                """
                SELECT payload
                FROM legacy_workflow_models
                WHERE model_id = ? AND version = ?
                """,
                (row["model_id"], row["version"]),
            ).fetchone()
            if existing is not None:
                if json.loads(existing["payload"]) != json.loads(row["payload"]):
                    raise ConflictError(
                        "legacy workflow model already exists with different content"
                    )
                continue
            connection.execute(
                """
                INSERT INTO legacy_workflow_models
                    (model_id, version, payload, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    row["model_id"],
                    row["version"],
                    row["payload"],
                    row["created_at"],
                ),
            )
        connection.execute("DROP TABLE models")

    @staticmethod
    def _insert_immutable(
        connection: sqlite3.Connection,
        table: str,
        key_columns: tuple[str, ...],
        values: tuple[Any, ...],
        columns: tuple[str, ...],
        payload: Mapping[str, Any],
    ) -> bool:
        placeholders = ", ".join("?" for _ in columns)
        try:
            connection.execute(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
                values,
            )
            return True
        except sqlite3.IntegrityError:
            where = " AND ".join(f"{column} = ?" for column in key_columns)
            existing = connection.execute(
                f"SELECT payload FROM {table} WHERE {where}",
                tuple(payload[column] for column in key_columns),
            ).fetchone()
            if existing is not None and json.loads(existing["payload"]) == dict(payload):
                return False
            raise ConflictError(f"{table} record already exists with different content")

    def save_workflow(self, payload: Mapping[str, Any]) -> bool:
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._transaction() as connection:
            return self._insert_immutable(
                connection,
                "workflows",
                ("workflow_id", "version"),
                (
                    payload["workflow_id"],
                    payload["version"],
                    serialized,
                    format_timestamp(utc_now()),
                ),
                ("workflow_id", "version", "payload", "created_at"),
                payload,
            )

    def list_workflows(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM workflows ORDER BY workflow_id, version"
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def get_workflow(self, workflow_id: str, version: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM workflows WHERE workflow_id = ? AND version = ?",
                (workflow_id, version),
            ).fetchone()
        return json.loads(row["payload"]) if row is not None else None

    def save_release_model(self, payload: Mapping[str, Any]) -> bool:
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._transaction() as connection:
            return self._insert_immutable(
                connection,
                "legacy_workflow_models",
                ("model_id", "version"),
                (
                    payload["model_id"],
                    payload["version"],
                    serialized,
                    format_timestamp(utc_now()),
                ),
                ("model_id", "version", "payload", "created_at"),
                payload,
            )

    def list_release_models(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM legacy_workflow_models ORDER BY model_id, version"
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def get_release_model(self, model_id: str, version: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT payload
                FROM legacy_workflow_models
                WHERE model_id = ? AND version = ?
                """,
                (model_id, version),
            ).fetchone()
        return json.loads(row["payload"]) if row is not None else None

    def save_model_artifact(self, payload: Mapping[str, Any]) -> bool:
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._transaction() as connection:
            return self._insert_immutable(
                connection,
                "model_artifacts",
                ("app_id", "aspect_bucket", "version"),
                (
                    payload["app_id"],
                    payload["aspect_bucket"],
                    payload["version"],
                    serialized,
                    format_timestamp(utc_now()),
                ),
                ("app_id", "aspect_bucket", "version", "payload", "created_at"),
                payload,
            )

    def list_model_artifacts(self, aspect_bucket: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as connection:
            if aspect_bucket is None:
                rows = connection.execute(
                    "SELECT payload FROM model_artifacts ORDER BY app_id, aspect_bucket, version"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT payload FROM model_artifacts WHERE aspect_bucket = ? ORDER BY app_id, version",
                    (aspect_bucket,),
                ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def save_model_bundle(self, payload: Mapping[str, Any]) -> bool:
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._transaction() as connection:
            return self._insert_immutable(
                connection,
                "model_bundles",
                ("bundle_id",),
                (
                    payload["bundle_id"],
                    payload["aspect_bucket"]["id"],
                    serialized,
                    payload["created_at"],
                ),
                ("bundle_id", "aspect_bucket", "payload", "created_at"),
                payload,
            )

    def get_model_bundle(self, bundle_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM model_bundles WHERE bundle_id = ?",
                (bundle_id,),
            ).fetchone()
        return json.loads(row["payload"]) if row is not None else None

    def set_current_model_bundle(self, aspect_bucket: str, bundle_id: str) -> None:
        with self._transaction() as connection:
            connection.execute(
                "INSERT INTO model_current_bundles (aspect_bucket, bundle_id, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(aspect_bucket) DO UPDATE SET bundle_id = excluded.bundle_id, updated_at = excluded.updated_at",
                (aspect_bucket, bundle_id, format_timestamp(utc_now())),
            )

    def get_current_model_bundle(self, aspect_bucket: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT bundle_id FROM model_current_bundles WHERE aspect_bucket = ?",
                (aspect_bucket,),
            ).fetchone()
        if row is None:
            return None
        return self.get_model_bundle(row["bundle_id"])

    def list_model_bundles(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM model_bundles ORDER BY aspect_bucket, bundle_id"
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def list_current_model_bundles(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT bundle_id FROM model_current_bundles ORDER BY aspect_bucket"
            ).fetchall()
        bundles: list[dict[str, Any]] = []
        for row in rows:
            bundle = self.get_model_bundle(row["bundle_id"])
            if bundle is not None:
                bundles.append(bundle)
        return bundles

    def save_release(self, payload: Mapping[str, Any]) -> bool:
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._transaction() as connection:
            return self._insert_immutable(
                connection,
                "releases",
                ("bundle_id",),
                (
                    payload["bundle_id"],
                    payload["status"],
                    serialized,
                    payload["created_at"],
                ),
                ("bundle_id", "status", "payload", "created_at"),
                payload,
            )

    def update_release_status(self, bundle_id: str, status: str) -> dict[str, Any] | None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT payload FROM releases WHERE bundle_id = ?",
                (bundle_id,),
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["payload"])
            payload["status"] = status
            connection.execute(
                "UPDATE releases SET status = ?, payload = ? WHERE bundle_id = ?",
                (status, json.dumps(payload, ensure_ascii=False, sort_keys=True), bundle_id),
            )
        return payload

    def list_releases(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM releases ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def get_release(self, bundle_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM releases WHERE bundle_id = ?",
                (bundle_id,),
            ).fetchone()
        return json.loads(row["payload"]) if row is not None else None

    def save_portal_workflow_package(self, document: Mapping[str, Any]) -> bool:
        serialized = json.dumps(document, ensure_ascii=False, sort_keys=True)
        workflow = document["workflow"]
        with self._transaction() as connection:
            return self._insert_immutable(
                connection,
                "portal_workflow_packages",
                ("bundle_id",),
                (
                    document["bundle_id"],
                    workflow["workflow_id"],
                    workflow["version"],
                    document["channel"],
                    document["rollout_percent"],
                    document["payload_sha256"],
                    serialized,
                    format_timestamp(utc_now()),
                ),
                (
                    "bundle_id",
                    "workflow_id",
                    "workflow_version",
                    "channel",
                    "rollout_percent",
                    "payload_sha256",
                    "payload",
                    "created_at",
                ),
                document,
            )

    def get_portal_workflow_package(self, bundle_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM portal_workflow_packages WHERE bundle_id = ?",
                (bundle_id,),
            ).fetchone()
        return json.loads(row["payload"]) if row is not None else None

    def list_portal_workflow_packages(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM portal_workflow_packages ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def select_portal_workflow_package(self, bundle_id: str) -> dict[str, Any] | None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT workflow_id, payload FROM portal_workflow_packages WHERE bundle_id = ?",
                (bundle_id,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                """
                INSERT INTO portal_workflow_current
                    (workflow_id, bundle_id, selected_at)
                VALUES (?, ?, ?)
                ON CONFLICT(workflow_id) DO UPDATE SET
                    bundle_id = excluded.bundle_id,
                    selected_at = excluded.selected_at
                """,
                (row["workflow_id"], bundle_id, format_timestamp(utc_now())),
            )
            return json.loads(row["payload"])

    def list_current_portal_workflow_packages(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT packages.payload
                FROM portal_workflow_current AS current
                JOIN portal_workflow_packages AS packages
                    ON packages.bundle_id = current.bundle_id
                ORDER BY current.workflow_id
                """
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def enroll_device_sync_token(self, device_id: str, token_sha256: str) -> bool:
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO device_sync_credentials
                    (device_id, token_sha256, issued_at)
                VALUES (?, ?, ?)
                """,
                (device_id, token_sha256, format_timestamp(utc_now())),
            )
            return cursor.rowcount > 0

    def get_device_sync_token_digest(self, device_id: str) -> str | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT token_sha256 FROM device_sync_credentials WHERE device_id = ?",
                (device_id,),
            ).fetchone()
        return str(row["token_sha256"]) if row is not None else None

    def revoke_device_sync_token(self, device_id: str) -> bool:
        with self._transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM device_sync_credentials WHERE device_id = ?",
                (device_id,),
            )
            return cursor.rowcount > 0

    def save_results(self, reports: list[Mapping[str, Any]]) -> int:
        inserted = 0
        with self._transaction() as connection:
            for report in reports:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO results
                        (event_id, session_id, device_id, bundle_id, status, occurred_at, payload)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report["event_id"],
                        report["session_id"],
                        report["device_id"],
                        report["bundle_id"],
                        report["status"],
                        report["occurred_at"],
                        json.dumps(report, ensure_ascii=False, sort_keys=True),
                    ),
                )
                inserted += cursor.rowcount
        return inserted

    def list_results(self, limit: int = 10_000) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM results ORDER BY occurred_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def save_exception(self, case: ExceptionCase) -> bool:
        payload = {
            "case_id": case.case_id,
            "event_id": case.event_id,
            "session_id": case.session_id,
            "device_id": case.device_id,
            "bundle_id": case.bundle_id,
            "reason": case.reason,
            "status": case.status.value,
            "frame_id": case.frame_id,
            "target_id": case.target_id,
            "retry_count": case.retry_count,
            "created_at": format_timestamp(case.created_at),
            "updated_at": format_timestamp(case.updated_at),
            "resolution": case.resolution,
        }
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO exceptions
                    (case_id, status, created_at, updated_at, payload)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    case.case_id,
                    case.status.value,
                    payload["created_at"],
                    payload["updated_at"],
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                ),
            )
            return cursor.rowcount == 1

    def list_exceptions(
        self,
        statuses: tuple[ExceptionStatus, ...] | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        query = "SELECT payload FROM exceptions"
        parameters: list[Any] = []
        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            query += f" WHERE status IN ({placeholders})"
            parameters.extend(status.value for status in statuses)
        query += " ORDER BY updated_at DESC LIMIT ?"
        parameters.append(limit)
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def resolve_exception(
        self,
        case_id: str,
        status: ExceptionStatus,
        resolution: str,
    ) -> dict[str, Any] | None:
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT payload FROM exceptions WHERE case_id = ?",
                (case_id,),
            ).fetchone()
            if row is None:
                return None
            payload = json.loads(row["payload"])
            payload["status"] = status.value
            payload["resolution"] = resolution
            payload["updated_at"] = format_timestamp(utc_now())
            connection.execute(
                """
                UPDATE exceptions
                SET status = ?, updated_at = ?, payload = ?
                WHERE case_id = ?
                """,
                (
                    status.value,
                    payload["updated_at"],
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    case_id,
                ),
            )
        return payload

    def append_audit(
        self,
        event_type: str,
        actor: str,
        subject_type: str,
        subject_id: str,
        payload: Mapping[str, Any] | None = None,
    ) -> None:
        with self._transaction() as connection:
            connection.execute(
                """
                INSERT INTO audit
                    (event_type, actor, subject_type, subject_id, occurred_at, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event_type,
                    actor,
                    subject_type,
                    subject_id,
                    format_timestamp(utc_now()),
                    json.dumps(payload or {}, ensure_ascii=False, sort_keys=True),
                ),
            )

    def list_audit(self, limit: int = 500) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM audit ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "subject_type": row["subject_type"],
                "subject_id": row["subject_id"],
                "occurred_at": row["occurred_at"],
                "payload": json.loads(row["payload"]),
            }
            for row in rows
        ]

    def list_audit_after(self, after_id: int, limit: int = 1_000) -> list[dict[str, Any]]:
        """Return new audit rows in write order for incremental observers."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM audit WHERE id > ? ORDER BY id ASC LIMIT ?",
                (after_id, limit),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "event_type": row["event_type"],
                "actor": row["actor"],
                "subject_type": row["subject_type"],
                "subject_id": row["subject_id"],
                "occurred_at": row["occurred_at"],
                "payload": json.loads(row["payload"]),
            }
            for row in rows
        ]
