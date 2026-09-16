import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from gateway.protocol import CommandState, GatewayCommand, GatewayResult


class CommandStore:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS executed_commands (
                idempotency_key TEXT PRIMARY KEY,
                command_id TEXT NOT NULL,
                executed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS command_ledger (
                command_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                result_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        self.connection.commit()

    def was_executed(self, idempotency_key: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM executed_commands WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        return row is not None

    def mark_executed(self, *, idempotency_key: str, command_id: str) -> None:
        with self.lock:
            self.connection.execute(
                "INSERT OR IGNORE INTO executed_commands(idempotency_key, command_id) "
                "VALUES (?, ?)",
                (idempotency_key, command_id),
            )
            self.connection.commit()

    def begin(self, command: GatewayCommand) -> GatewayResult | None:
        """Insert PROCESSING, or return the durable result for a redelivery."""
        now = datetime.now(UTC).isoformat()
        with self.lock:
            row = self.connection.execute(
                "SELECT * FROM command_ledger WHERE idempotency_key = ? OR command_id = ?",
                (command.request_id, command.command_id),
            ).fetchone()
            if row is not None:
                if row["status"] == "PROCESSING":
                    return GatewayResult.unknown(
                        command_id=command.command_id,
                        request_id=command.request_id,
                        code="command_processing_after_restart",
                        message="Command may have reached the controller; reconciliation required",
                    )
                if row["result_json"]:
                    return GatewayResult.model_validate(json.loads(row["result_json"]))
                return GatewayResult.unknown(
                    command_id=command.command_id,
                    request_id=command.request_id,
                    code="command_result_missing",
                    message="Command result is unavailable; reconciliation required",
                )
            self.connection.execute(
                "INSERT INTO command_ledger("
                "command_id, request_id, idempotency_key, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    command.command_id,
                    command.request_id,
                    command.request_id,
                    "PROCESSING",
                    command.created_at.isoformat(),
                    now,
                ),
            )
            self.connection.commit()
        return None

    def finish(self, command: GatewayCommand, result: GatewayResult) -> None:
        with self.lock:
            self.connection.execute(
                "UPDATE command_ledger SET status = ?, result_json = ?, updated_at = ? "
                "WHERE command_id = ?",
                (
                    result.status.value,
                    result.model_dump_json(),
                    datetime.now(UTC).isoformat(),
                    command.command_id,
                ),
            )
            if result.status == CommandState.CONFIRMED:
                self.connection.execute(
                    "INSERT OR IGNORE INTO executed_commands(idempotency_key, command_id) "
                    "VALUES (?, ?)",
                    (command.request_id, command.command_id),
                )
            self.connection.commit()

    def close(self) -> None:
        self.connection.close()
